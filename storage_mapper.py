"""
Storage Mapper with Pricing Integration
A configurable storage mapping system for SAP workloads on Azure

Features:
- HANA database storage mapping by disk size
- Non-HANA database storage with configurable growth factor
- Application server base storage configurations
- Azure Retail Prices API integration for managed disks
- Configurable via JSON lookup file
"""

import csv
import json
import math
import re
import requests
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from collections import defaultdict


# Global variables for caching
_STORAGE_CONFIG = None
_PRICING_CACHE = {}


@dataclass
class VMData:
    """Represents VM data from input"""
    row_id: int  # PRIMARY KEY for matching across modules
    vm_name: str
    cpu: Optional[float]
    ram: Optional[float]
    disk: Optional[float]
    os: str
    database_type: Optional[str]
    environment: str
    quantity: int = 1  # Default to 1 if not provided in input


@dataclass
class VMMapping:
    """Represents VM SKU mapping result"""
    row_id: int  # PRIMARY KEY for matching across modules
    vm_name: str
    azure_sku: str
    vcpu: int
    ram_gb: int


def load_storage_config(config_path: str = "data/storage_mapping_config.json") -> Dict:
    """
    Load storage mapping configuration from JSON file

    Args:
        config_path: Path to storage mapping config JSON

    Returns:
        Dictionary containing storage configuration
    """
    global _STORAGE_CONFIG

    if _STORAGE_CONFIG is not None:
        return _STORAGE_CONFIG

    try:
        with open(config_path, 'r') as f:
            _STORAGE_CONFIG = json.load(f)
        return _STORAGE_CONFIG
    except FileNotFoundError:
        print(f"Error: Storage config file not found at {config_path}")
        raise
    except json.JSONDecodeError as e:
        print(f"Error: Failed to parse JSON config: {e}")
        raise


def load_vm_input_data(csv_path: str) -> List[VMData]:
    """
    Load VM input data from CSV

    Args:
        csv_path: Path to input CSV file

    Returns:
        List of VMData objects
    """
    vms = []
    with open(csv_path, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                # Extract row_id (PRIMARY KEY for matching across modules)
                row_id = int(row['row_id']) if 'row_id' in row and row['row_id'].strip() else None
                if row_id is None:
                    print(f"Warning: Skipping row without row_id for VM {row.get('VM Name', 'Unknown')}")
                    continue

                # Sanitize VM name to remove invisible Unicode characters
                vm_name = row['VM Name'].replace('\u200b', '').replace('\ufeff', '').strip()

                # Extract quantity (default to 1 if not present or invalid)
                quantity = 1
                if 'Quantity' in row and row['Quantity'].strip():
                    try:
                        quantity = int(float(row['Quantity']))  # Convert to float first, then int
                    except (ValueError, TypeError):
                        quantity = 1

                vm = VMData(
                    row_id=row_id,
                    vm_name=vm_name,
                    cpu=float(row['CPU (cores/vCPU)']) if row['CPU (cores/vCPU)'].strip() else None,
                    ram=float(row['RAM (GB)']) if row['RAM (GB)'].strip() else None,
                    disk=float(row['Disk (GB)']) if row['Disk (GB)'].strip() else None,
                    os=row['Operating System'],
                    database_type=row['Database Name / Type'].strip() if row['Database Name / Type'].strip() else None,
                    environment=row['Environment (Dev/UAT/Prod)'],
                    quantity=quantity
                )
                vms.append(vm)
            except (ValueError, KeyError) as e:
                print(f"Warning: Skipping row for VM {row.get('VM Name', 'Unknown')}: {e}")

    return vms


def load_vm_mapping_results(csv_path: str) -> Dict[int, VMMapping]:
    """
    Load VM SKU mapping results from previous step

    Args:
        csv_path: Path to VM mapping results CSV

    Returns:
        Dictionary mapping row_id to VMMapping object (row_id is PRIMARY KEY)
    """
    mappings = {}
    try:
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    # Extract row_id (PRIMARY KEY)
                    row_id = int(row['row_id']) if 'row_id' in row and row['row_id'].strip() else None
                    if row_id is None:
                        print(f"Warning: Skipping mapping without row_id for VM {row.get('vm_name', 'Unknown')}")
                        continue

                    if row['recommended_sku'] != 'NO_MATCH':
                        # Sanitize VM name to remove invisible Unicode characters
                        vm_name = row['vm_name'].replace('\u200b', '').replace('\ufeff', '').strip()

                        mapping = VMMapping(
                            row_id=row_id,
                            vm_name=vm_name,
                            azure_sku=row['recommended_sku'],
                            vcpu=int(row['vcpu']) if row['vcpu'] != 'N/A' else 0,
                            ram_gb=int(row['ram_gb']) if row['ram_gb'] != 'N/A' else 0
                        )
                        mappings[row_id] = mapping  # Use row_id as key, NOT vm_name
                except (ValueError, KeyError) as e:
                    print(f"Warning: Skipping mapping for VM {row.get('vm_name', 'Unknown')}: {e}")
    except FileNotFoundError:
        print(f"Warning: VM mapping file not found at {csv_path}")
        print("Will proceed without VM SKU context")

    return mappings


def parse_disk_spec(spec: str) -> Tuple[int, str]:
    """
    Parse disk specification like "4 x P6" into quantity and SKU

    Args:
        spec: Disk specification string

    Returns:
        Tuple of (quantity, sku)
    """
    match = re.match(r'(\d+)\s*x\s*([A-Z]\d+)', spec)
    if match:
        return int(match.group(1)), match.group(2)
    return 1, spec


def match_hana_storage_config_by_ram(ram_gb: float, config: Dict) -> Optional[Dict]:
    """
    Match HANA storage configuration by Azure VM RAM size

    Args:
        ram_gb: Azure VM RAM in GB
        config: Storage configuration dict

    Returns:
        Matched HANA configuration or None
    """
    hana_configs = config.get('hana_storage_configurations', [])

    if not hana_configs:
        return None

    # Parse RAM ranges from config and find best match
    best_match = None
    min_diff = float('inf')

    for hana_config in hana_configs:
        ram_range = hana_config.get('ram_range', '')

        # Parse RAM range (e.g., "192 GiB", "1792 GiB", "875-1024 GiB")
        if '-' in ram_range:
            # Range format: "875-1024 GiB"
            parts = ram_range.replace(' GiB', '').replace(',', '').split('-')
            try:
                min_ram = float(parts[0])
                max_ram = float(parts[1])

                # Check if VM RAM falls within this range
                if min_ram <= ram_gb <= max_ram:
                    return hana_config

                # Track closest match
                if ram_gb < min_ram:
                    diff = min_ram - ram_gb
                else:
                    diff = ram_gb - max_ram

                if diff < min_diff:
                    min_diff = diff
                    best_match = hana_config
            except (ValueError, IndexError):
                continue
        else:
            # Single value format: "192 GiB" or "1,792 GiB"
            try:
                config_ram = float(ram_range.replace(' GiB', '').replace(',', ''))

                # Exact match or close match (within 10%)
                if abs(ram_gb - config_ram) / config_ram <= 0.10:
                    return hana_config

                # Track closest match
                diff = abs(ram_gb - config_ram)
                if diff < min_diff:
                    min_diff = diff
                    best_match = hana_config
            except (ValueError, AttributeError):
                continue

    # Return closest match if no exact match found
    return best_match


def match_hana_storage_config(disk_size_gb: float, config: Dict) -> Optional[Dict]:
    """
    Match HANA storage configuration by disk size (DEPRECATED - use match_hana_storage_config_by_ram)

    Args:
        disk_size_gb: Required disk size in GB
        config: Storage configuration dict

    Returns:
        Matched HANA configuration or None
    """
    hana_configs = config.get('hana_storage_configurations', [])

    # Sort by total storage size
    sorted_configs = sorted(hana_configs, key=lambda x: x['total_storage_gb'])

    # Find smallest config where total >= input disk size
    for hana_config in sorted_configs:
        if hana_config['total_storage_gb'] >= disk_size_gb:
            return hana_config

    # If input exceeds max config, return largest available
    if sorted_configs:
        return sorted_configs[-1]

    return None


def select_premium_disk_by_size(required_gb: float, config: Dict, prefer_single: bool = True) -> List[Dict]:
    """
    Select appropriate Premium SSD disk(s) for required size
    This is a simple fallback - use optimize_disk_combination for cost optimization

    Args:
        required_gb: Required disk size in GB
        config: Storage configuration dict
        prefer_single: Prefer single disk if possible

    Returns:
        List of disk configurations
    """
    premium_ssds = config['disk_sku_reference']['premium_ssd']

    # Sort by size
    sorted_ssds = sorted(premium_ssds.items(), key=lambda x: x[1]['size_gb'])

    # Find smallest disk that meets requirement
    for sku, details in sorted_ssds:
        if details['size_gb'] >= required_gb:
            return [{
                'sku': sku,
                'quantity': 1,
                'size_gb': details['size_gb'],
                'type': details['type']
            }]

    # If required size exceeds P80 (32TB), use multiple P80 disks
    max_disk_size = 32768  # P80
    num_disks = math.ceil(required_gb / max_disk_size)

    return [{
        'sku': 'P80',
        'quantity': num_disks,
        'size_gb': num_disks * max_disk_size,
        'type': 'Premium_LRS'
    }]


def optimize_uniform_disk_selection(required_gb: float, config: Dict, pricing_api: 'AzureStoragePricingAPI', max_disks: int = 8) -> List[Dict]:
    """
    Select optimal number of same-sized Premium SSD disks for Non-HANA databases

    Args:
        required_gb: Required disk size in GB
        config: Storage configuration dict
        pricing_api: Pricing API to get disk costs
        max_disks: Maximum number of disks to consider

    Returns:
        List with single disk configuration (quantity x same SKU)
    """
    premium_ssds = config['disk_sku_reference']['premium_ssd']

    # Get pricing for all disk options
    disk_options = []
    for sku, details in premium_ssds.items():
        price = pricing_api.get_disk_pricing(sku, details['type'])
        if price is not None:
            disk_options.append({
                'sku': sku,
                'size_gb': details['size_gb'],
                'type': details['type'],
                'price_per_disk': price
            })

    if not disk_options:
        # Fallback to simple selection if no pricing available
        return select_premium_disk_by_size(required_gb, config)

    # Sort by size (ascending)
    disk_options.sort(key=lambda x: x['size_gb'])

    best_combination = None
    best_cost = float('inf')
    best_waste_ratio = float('inf')

    # For each disk size, calculate how many disks needed
    for disk in disk_options:
        # Calculate number of disks needed
        num_disks_needed = math.ceil(required_gb / disk['size_gb'])

        # Skip if exceeds max disks
        if num_disks_needed > max_disks:
            continue

        total_size = num_disks_needed * disk['size_gb']
        total_cost = num_disks_needed * disk['price_per_disk']
        waste = total_size - required_gb
        waste_ratio = waste / required_gb if required_gb > 0 else 0

        # Select based on: lowest cost, then lowest waste ratio, then fewer disks
        if (total_cost < best_cost or
            (total_cost == best_cost and waste_ratio < best_waste_ratio)):
            best_cost = total_cost
            best_waste_ratio = waste_ratio
            best_combination = [{
                'sku': disk['sku'],
                'quantity': num_disks_needed,
                'size_gb': total_size,
                'type': disk['type'],
                'cost': total_cost
            }]

    if best_combination:
        return best_combination

    # Fallback to simple selection
    return select_premium_disk_by_size(required_gb, config)


def optimize_disk_combination(required_gb: float, config: Dict, pricing_api: 'AzureStoragePricingAPI', max_disks: int = 4) -> List[Dict]:
    """
    Find the most cost-effective combination of Premium SSD disks

    Args:
        required_gb: Required disk size in GB
        config: Storage configuration dict
        pricing_api: Pricing API to get disk costs
        max_disks: Maximum number of disks to consider in combination

    Returns:
        List of disk configurations that form the optimal combination
    """
    premium_ssds = config['disk_sku_reference']['premium_ssd']

    # Available disk SKUs sorted by size
    disk_options = []
    for sku, details in premium_ssds.items():
        price = pricing_api.get_disk_pricing(sku, details['type'])
        if price is not None:
            disk_options.append({
                'sku': sku,
                'size_gb': details['size_gb'],
                'type': details['type'],
                'price': price
            })

    # Sort by size (ascending)
    disk_options.sort(key=lambda x: x['size_gb'])

    if not disk_options:
        # Fallback to simple selection if no pricing available
        return select_premium_disk_by_size(required_gb, config)

    # Find all valid combinations
    best_combination = None
    best_cost = float('inf')
    best_waste = float('inf')

    # Try single disk first
    for disk in disk_options:
        if disk['size_gb'] >= required_gb:
            cost = disk['price']
            waste = disk['size_gb'] - required_gb
            if cost < best_cost or (cost == best_cost and waste < best_waste):
                best_cost = cost
                best_waste = waste
                best_combination = [{
                    'sku': disk['sku'],
                    'quantity': 1,
                    'size_gb': disk['size_gb'],
                    'type': disk['type'],
                    'cost': cost
                }]

    # Try combinations of 2 disks
    for i, disk1 in enumerate(disk_options):
        for disk2 in disk_options[i:]:  # Allow same disk type
            total_size = disk1['size_gb'] + disk2['size_gb']
            if total_size >= required_gb:
                cost = disk1['price'] + disk2['price']
                waste = total_size - required_gb

                # Prefer if: cheaper, or same cost but less waste, or same cost and waste but fewer disks
                if cost < best_cost or (cost == best_cost and waste < best_waste):
                    best_cost = cost
                    best_waste = waste

                    # Combine if same SKU
                    if disk1['sku'] == disk2['sku']:
                        best_combination = [{
                            'sku': disk1['sku'],
                            'quantity': 2,
                            'size_gb': total_size,
                            'type': disk1['type'],
                            'cost': cost
                        }]
                    else:
                        best_combination = [
                            {
                                'sku': disk1['sku'],
                                'quantity': 1,
                                'size_gb': disk1['size_gb'],
                                'type': disk1['type'],
                                'cost': disk1['price']
                            },
                            {
                                'sku': disk2['sku'],
                                'quantity': 1,
                                'size_gb': disk2['size_gb'],
                                'type': disk2['type'],
                                'cost': disk2['price']
                            }
                        ]

    # Try combinations of 3 disks (more permutations)
    if max_disks >= 3:
        for i, disk1 in enumerate(disk_options):
            for j, disk2 in enumerate(disk_options[i:], i):
                for disk3 in disk_options[j:]:
                    total_size = disk1['size_gb'] + disk2['size_gb'] + disk3['size_gb']
                    if total_size >= required_gb:
                        cost = disk1['price'] + disk2['price'] + disk3['price']
                        waste = total_size - required_gb

                        if cost < best_cost or (cost == best_cost and waste < best_waste):
                            best_cost = cost
                            best_waste = waste

                            # Count quantities of each SKU
                            sku_counts = {}
                            for disk in [disk1, disk2, disk3]:
                                sku_counts[disk['sku']] = sku_counts.get(disk['sku'], 0) + 1

                            best_combination = []
                            for sku, count in sku_counts.items():
                                disk_info = next(d for d in [disk1, disk2, disk3] if d['sku'] == sku)
                                best_combination.append({
                                    'sku': sku,
                                    'quantity': count,
                                    'size_gb': disk_info['size_gb'] * count,
                                    'type': disk_info['type'],
                                    'cost': disk_info['price'] * count
                                })

    # Try combinations of 4 disks
    if max_disks >= 4:
        for i, disk1 in enumerate(disk_options):
            for j, disk2 in enumerate(disk_options[i:], i):
                for k, disk3 in enumerate(disk_options[j:], j):
                    for disk4 in disk_options[k:]:
                        total_size = disk1['size_gb'] + disk2['size_gb'] + disk3['size_gb'] + disk4['size_gb']
                        if total_size >= required_gb:
                            cost = disk1['price'] + disk2['price'] + disk3['price'] + disk4['price']
                            waste = total_size - required_gb

                            if cost < best_cost or (cost == best_cost and waste < best_waste):
                                best_cost = cost
                                best_waste = waste

                                # Count quantities of each SKU
                                sku_counts = {}
                                for disk in [disk1, disk2, disk3, disk4]:
                                    sku_counts[disk['sku']] = sku_counts.get(disk['sku'], 0) + 1

                                best_combination = []
                                for sku, count in sku_counts.items():
                                    disk_info = next(d for d in [disk1, disk2, disk3, disk4] if d['sku'] == sku)
                                    best_combination.append({
                                        'sku': sku,
                                        'quantity': count,
                                        'size_gb': disk_info['size_gb'] * count,
                                        'type': disk_info['type'],
                                        'cost': disk_info['price'] * count
                                    })

    if best_combination:
        return best_combination

    # Fallback to simple selection
    return select_premium_disk_by_size(required_gb, config)


def get_swap_size_by_ram(ram_gb: float, config: Dict) -> int:
    """
    Calculate SWAP FS size based on RAM

    Args:
        ram_gb: RAM size in GB
        config: Storage configuration dict

    Returns:
        SWAP size in GB
    """
    rules = config.get('swap_fs_calculation_rules', {}).get('rules', [])

    for rule in rules:
        if rule['min_ram_gb'] <= ram_gb <= rule['max_ram_gb']:
            return rule['swap_size_gb']

    # Default fallback
    return 16


def match_app_server_base_config(vcpu: int, ram_gb: float, config: Dict) -> Optional[Dict]:
    """
    Match application server base configuration by RAM (not vCPU)

    Args:
        vcpu: Number of vCPUs (not used for matching)
        ram_gb: RAM in GB (used for matching)
        config: Storage configuration dict

    Returns:
        Matched app server configuration or None
    """
    app_configs = config.get('application_server_base_configurations', [])

    # Match by RAM range
    for app_config in app_configs:
        min_ram = app_config.get('min_ram_gb', 0)
        max_ram = app_config.get('max_ram_gb', 999999)

        if min_ram <= ram_gb <= max_ram:
            return app_config

    # Fallback: if no match found, return smallest config
    if app_configs:
        return app_configs[-1]

    return None


def calculate_hana_storage(vm_data: VMData, vm_mapping: Optional[VMMapping], config: Dict) -> Dict:
    """
    Calculate storage configuration for HANA database based on Azure VM RAM

    Args:
        vm_data: VM input data
        vm_mapping: VM SKU mapping result (required for HANA - contains Azure VM specs)
        config: Storage configuration dict

    Returns:
        Storage configuration dictionary
    """
    # HANA storage should be based on Azure VM RAM, not on-prem disk size
    if not vm_mapping or not vm_mapping.ram_gb:
        return {
            'type': 'HANA',
            'error': 'Missing Azure VM mapping - HANA storage requires Azure VM SKU RAM',
            'disks': [],
            'vcpu': None,
            'ram_gb': None
        }

    # Match storage configuration by Azure VM RAM
    matched_config = match_hana_storage_config_by_ram(vm_mapping.ram_gb, config)

    if not matched_config:
        return {
            'type': 'HANA',
            'error': f'No matching HANA storage configuration found for {vm_mapping.ram_gb} GB RAM',
            'disks': [],
            'vcpu': vm_mapping.vcpu if vm_mapping else None,
            'ram_gb': vm_mapping.ram_gb if vm_mapping else None
        }

    # Parse disk specifications
    disks = []
    disk_sku_ref = config['disk_sku_reference']['premium_ssd']

    for mount, disk_spec in matched_config['disks'].items():
        quantity, sku = parse_disk_spec(disk_spec['spec'])

        # Get disk size from reference
        if sku in disk_sku_ref:
            size_gb = disk_sku_ref[sku]['size_gb']
            disk_type = disk_sku_ref[sku]['type']
        else:
            size_gb = disk_spec['total_size_gb']
            disk_type = 'Premium_LRS'

        disks.append({
            'mount_point': mount,
            'sku': sku,
            'quantity': quantity,
            'size_gb_per_disk': size_gb,
            'total_size_gb': disk_spec['total_size_gb'],
            'type': disk_type,
            'spec': disk_spec['spec']
        })

    return {
        'type': 'HANA',
        'azure_vm_sku': vm_mapping.azure_sku if vm_mapping else None,
        'azure_vm_ram_gb': vm_mapping.ram_gb,
        'matched_config_total_gb': matched_config['total_storage_gb'],
        'matched_ram_range': matched_config.get('ram_range', 'N/A'),
        'vcpu': vm_mapping.vcpu if vm_mapping else None,
        'ram_gb': vm_mapping.ram_gb if vm_mapping else None,
        'disks': disks
    }


def calculate_non_hana_db_storage(vm_data: VMData, vm_mapping: Optional[VMMapping], config: Dict, growth_factor: float, pricing_api: Optional['AzureStoragePricingAPI'] = None) -> Dict:
    """
    Calculate storage configuration for Non-HANA database with cost optimization

    Args:
        vm_data: VM input data
        vm_mapping: VM SKU mapping result (optional)
        config: Storage configuration dict
        growth_factor: Growth factor to apply
        pricing_api: Pricing API for cost optimization (optional)

    Returns:
        Storage configuration dictionary
    """
    if vm_data.disk is None:
        return {
            'type': 'NON_HANA_DB',
            'error': 'Missing disk size',
            'disks': []
        }

    required_disk_gb = vm_data.disk * growth_factor

    # Use uniform disk selection (same-sized disks) for Non-HANA DBs
    if pricing_api:
        selected_disks = optimize_uniform_disk_selection(required_disk_gb, config, pricing_api, max_disks=8)
    else:
        # Fallback to simple selection
        selected_disks = select_premium_disk_by_size(
            required_disk_gb,
            config,
            prefer_single=config['configuration'].get('prefer_single_disk_for_non_hana', True)
        )

    disks = []
    for disk in selected_disks:
        disks.append({
            'mount_point': 'data_disk',
            'sku': disk['sku'],
            'quantity': disk['quantity'],
            'size_gb_per_disk': disk['size_gb'] // disk['quantity'],
            'total_size_gb': disk['size_gb'],
            'type': disk['type'],
            'spec': f"{disk['quantity']} x {disk['sku']}"
        })

    return {
        'type': 'NON_HANA_DB',
        'input_disk_gb': vm_data.disk,
        'growth_factor': growth_factor,
        'required_disk_gb': required_disk_gb,
        'vcpu': vm_mapping.vcpu if vm_mapping else None,
        'ram_gb': vm_mapping.ram_gb if vm_mapping else None,
        'disks': disks
    }


def calculate_app_server_storage(vm_data: VMData, vm_mapping: Optional[VMMapping], config: Dict) -> Dict:
    """
    Calculate storage configuration for Application server

    Args:
        vm_data: VM input data
        vm_mapping: VM SKU mapping result
        config: Storage configuration dict

    Returns:
        Storage configuration dictionary
    """
    # Get vCPU and RAM from mapping or estimate from input
    vcpu = vm_mapping.vcpu if vm_mapping else (int(vm_data.cpu) if vm_data.cpu else 2)
    ram_gb = vm_mapping.ram_gb if vm_mapping else (vm_data.ram if vm_data.ram else 8)

    # Match base configuration by RAM (not vCPU)
    base_config = match_app_server_base_config(vcpu, ram_gb, config)

    if not base_config:
        return {
            'type': 'APP_SERVER',
            'error': 'No matching app server configuration found',
            'disks': []
        }

    disks = []
    total_provisioned_gb = 0

    # Add base disks only - ignore on-prem disk size for APP servers
    for mount, disk_info in base_config['disks'].items():
        # Get actual size (what Azure provisions) and logical size (what we requested)
        actual_size_gb = disk_info.get('actual_size_gb', disk_info.get('size_gb', 64))
        logical_size_gb = disk_info.get('logical_size_gb', actual_size_gb)

        # Determine SKU
        if 'sku' in disk_info:
            sku = disk_info['sku']
        else:
            # Map actual size to appropriate Standard SSD SKU
            sku = map_size_to_standard_ssd_sku(actual_size_gb, config)

        disks.append({
            'mount_point': mount,
            'sku': sku,
            'quantity': 1,
            'size_gb_per_disk': actual_size_gb,
            'total_size_gb': actual_size_gb,
            'type': disk_info['type'],
            'spec': f"1 x {sku}"
        })

        total_provisioned_gb += actual_size_gb

    return {
        'type': 'APP_SERVER',
        'vcpu': vcpu,
        'ram_gb': ram_gb,
        'base_config_total_gb': base_config.get('total_provisioned_gb', total_provisioned_gb),
        'disks': disks
    }


def map_size_to_standard_ssd_sku(size_gb: int, config: Dict) -> str:
    """
    Map size in GB to appropriate Standard SSD SKU

    Args:
        size_gb: Size in GB
        config: Storage configuration dict

    Returns:
        Standard SSD SKU name
    """
    standard_ssds = config['disk_sku_reference']['standard_ssd']
    sorted_ssds = sorted(standard_ssds.items(), key=lambda x: x[1]['size_gb'])

    for sku, details in sorted_ssds:
        if details['size_gb'] >= size_gb:
            return sku

    # Return largest if no match
    return sorted_ssds[-1][0]


class AzureStoragePricingAPI:
    """Interface to Azure Retail Prices API for Managed Disks"""

    BASE_URL = "https://prices.azure.com/api/retail/prices"

    def __init__(self, region: str = "northeurope", currency: str = "USD"):
        self.region = region
        self.currency = currency
        self.cache = {}

    def get_disk_pricing_all_tiers(self, disk_sku: str, disk_type: str = "Premium_LRS") -> Dict[str, Optional[float]]:
        """
        Get pricing for all tiers (PAYG, 1Y RI, 3Y RI) for Azure Managed Disk
        Note: Managed Disk reservations are capacity-based and may not be available in API

        Args:
            disk_sku: Disk SKU (e.g., "P6", "P10", "E10")
            disk_type: Disk type (Premium_LRS or StandardSSD_LRS)

        Returns:
            Dict with 'payg', 'ri_1y', 'ri_3y' keys containing monthly costs
        """
        cache_key = f"{disk_sku}_{disk_type}_{self.region}_all_tiers"

        if cache_key in self.cache:
            return self.cache[cache_key]

        result = {
            'payg': None,
            'ri_1y': None,
            'ri_3y': None
        }

        try:
            # Determine product name and SKU format
            if disk_type == "Premium_LRS":
                product_name = "Premium SSD Managed Disks"
                sku_name = f"{disk_sku} LRS"
            elif disk_type == "StandardSSD_LRS":
                product_name = "Standard SSD Managed Disks"
                sku_name = f"{disk_sku} LRS"
            else:
                self.cache[cache_key] = result
                return result

            filters = [
                f"serviceName eq 'Storage'",
                f"armRegionName eq '{self.region}'",
                f"productName eq '{product_name}'",
                f"skuName eq '{sku_name}'"
            ]

            filter_string = " and ".join(filters)

            params = {
                "currencyCode": self.currency,
                "$filter": filter_string
            }

            response = requests.get(self.BASE_URL, params=params, timeout=10)
            response.raise_for_status()

            data = response.json()

            if data.get('Items'):
                expected_meter = f"{disk_sku} LRS Disk"

                for item in data['Items']:
                    meter_name = item.get('meterName', '')
                    sku_name_item = item.get('skuName', '').lower()

                    # Must match exactly "{SKU} LRS Disk" format
                    if meter_name != expected_meter:
                        continue

                    # Safety check: Skip any Spot or Low Priority pricing (though unlikely for disks)
                    if 'spot' in sku_name_item or 'low priority' in sku_name_item:
                        continue

                    retail_price = item.get('retailPrice')
                    unit_of_measure = item.get('unitOfMeasure', '')
                    reservation_term = item.get('reservationTerm')

                    if retail_price is not None:
                        # IMPORTANT: Azure API pricing format varies by reservation term!
                        # - PAYG: Can be per Hour or per Month (check unit_of_measure)
                        # - 1Y/3Y RI: Returns TOTAL UPFRONT COST (divide by months)
                        # Note: Storage pricing may differ from VM pricing

                        if reservation_term == '3 Years':
                            # retail_price is total 3-year cost, convert to monthly
                            result['ri_3y'] = retail_price / 36.0
                        elif reservation_term == '1 Year':
                            # retail_price is total 1-year cost, convert to monthly
                            result['ri_1y'] = retail_price / 12.0
                        elif reservation_term is None:
                            # PAYG: Check unit of measure
                            # Only set if we don't have a price yet (prefer first match)
                            if result['payg'] is None:
                                if 'Month' in unit_of_measure:
                                    result['payg'] = retail_price
                                elif 'Hour' in unit_of_measure:
                                    result['payg'] = retail_price * 730
                                else:
                                    result['payg'] = retail_price

            # Azure Managed Disk Reservations work differently (capacity-based, not per-SKU)
            # We only use PAYG pricing for storage. Total cost = monthly PAYG × contract duration
            # Set RI tiers to same as PAYG (no discounts for disk reservations)
            if result['payg']:
                result['ri_1y'] = result['payg']
                result['ri_3y'] = result['payg']

            self.cache[cache_key] = result
            return result

        except Exception as e:
            # Cache failure to avoid repeated requests
            self.cache[cache_key] = result
            return result

    def get_disk_pricing(self, disk_sku: str, disk_type: str = "Premium_LRS") -> Optional[float]:
        """
        Get PAYG (pay-as-you-go) monthly pricing for Azure Managed Disk

        Args:
            disk_sku: Disk SKU (e.g., "P6", "P10", "E10")
            disk_type: Disk type (Premium_LRS or StandardSSD_LRS)

        Returns:
            Monthly cost for the disk, or None if not available
        """
        pricing_all_tiers = self.get_disk_pricing_all_tiers(disk_sku, disk_type)
        return pricing_all_tiers.get('payg')


def calculate_storage_cost(storage_config: Dict, pricing_api: AzureStoragePricingAPI) -> Dict:
    """
    Calculate total storage cost for configuration across all pricing tiers

    Args:
        storage_config: Storage configuration dictionary
        pricing_api: AzureStoragePricingAPI instance

    Returns:
        Dictionary with cost breakdown for all three pricing tiers
    """
    disk_costs = []
    total_cost_payg = 0.0
    total_cost_ri_1y = 0.0
    total_cost_ri_3y = 0.0

    for disk in storage_config.get('disks', []):
        sku = disk['sku']
        quantity = disk['quantity']
        disk_type = disk['type']

        # Get pricing for all tiers
        pricing_tiers = pricing_api.get_disk_pricing_all_tiers(sku, disk_type)

        price_payg = pricing_tiers.get('payg')
        price_ri_1y = pricing_tiers.get('ri_1y')
        price_ri_3y = pricing_tiers.get('ri_3y')

        # Calculate costs for each tier
        cost_payg = (price_payg * quantity) if price_payg is not None else None
        cost_ri_1y = (price_ri_1y * quantity) if price_ri_1y is not None else None
        cost_ri_3y = (price_ri_3y * quantity) if price_ri_3y is not None else None

        if cost_payg is not None:
            total_cost_payg += cost_payg
        if cost_ri_1y is not None:
            total_cost_ri_1y += cost_ri_1y
        if cost_ri_3y is not None:
            total_cost_ri_3y += cost_ri_3y

        disk_costs.append({
            'mount_point': disk['mount_point'],
            'spec': disk['spec'],
            'sku': sku,
            'quantity': quantity,
            'size_gb': disk['total_size_gb'],
            'price_per_disk_payg': price_payg,
            'price_per_disk_ri_1y': price_ri_1y,
            'price_per_disk_ri_3y': price_ri_3y,
            'total_cost_payg': cost_payg,
            'total_cost_ri_1y': cost_ri_1y,
            'total_cost_ri_3y': cost_ri_3y
        })

    return {
        'disk_costs': disk_costs,
        'total_monthly_cost_payg': total_cost_payg if total_cost_payg > 0 else None,
        'total_monthly_cost_ri_1y': total_cost_ri_1y if total_cost_ri_1y > 0 else None,
        'total_monthly_cost_ri_3y': total_cost_ri_3y if total_cost_ri_3y > 0 else None
    }


def map_storage_for_vm(vm_data: VMData, vm_mapping: Optional[VMMapping], config: Dict, pricing_api: Optional['AzureStoragePricingAPI'] = None) -> Dict:
    """
    Main function to map storage for a VM

    Args:
        vm_data: VM input data
        vm_mapping: VM SKU mapping result (optional)
        config: Storage configuration dict
        pricing_api: Pricing API for cost optimization (optional)

    Returns:
        Complete storage mapping dictionary
    """
    # Determine VM type based on database_type
    db_type_upper = vm_data.database_type.upper() if vm_data.database_type else ""

    if 'HANA' in db_type_upper:
        # HANA database
        storage_config = calculate_hana_storage(vm_data, vm_mapping, config)
    elif db_type_upper in ['APPLICATION', 'APP']:
        # Application server (no database)
        storage_config = calculate_app_server_storage(vm_data, vm_mapping, config)
    elif vm_data.database_type and db_type_upper not in ['', 'N/A', 'NONE']:
        # Non-HANA database (Oracle, SQL Server, DB2, App+DB, etc.)
        growth_factor = config['configuration'].get('default_growth_factor_non_hana_db', 1.1)
        storage_config = calculate_non_hana_db_storage(vm_data, vm_mapping, config, growth_factor, pricing_api)
    else:
        # Default to application server if no database type
        storage_config = calculate_app_server_storage(vm_data, vm_mapping, config)

    return storage_config


def generate_output(results: List[Dict], config: Dict):
    """
    Generate console output and CSV export

    Args:
        results: List of storage mapping results
        config: Storage configuration dict
    """
    region = config['configuration'].get('region', 'northeurope').upper()

    # Console output
    print("\n" + "=" * 120)
    print("STORAGE MAPPING & PRICING RESULTS")
    print(f"Region: {region} | Managed Disks (Monthly Rates)")
    print("=" * 120 + "\n")

    for result in results:
        vm_name = result['vm_name']
        storage_config = result['storage_config']
        cost_breakdown = result['cost_breakdown']

        print("=" * 120)
        print(f"VM: {vm_name}")
        print(f"Type: {storage_config['type']} | Environment: {result['environment']}")

        if 'error' in storage_config:
            print(f"ERROR: {storage_config['error']}")
            print()
            continue

        # Print storage details based on type
        if storage_config['type'] == 'HANA':
            print(f"Database: {result['database_type']}")
            print(f"Azure VM SKU: {storage_config.get('azure_vm_sku', 'N/A')} | vCPU: {storage_config.get('vcpu', 'N/A')} | RAM: {storage_config.get('ram_gb', 'N/A')} GB")
            print(f"Matched Storage Config: {storage_config['matched_config_total_gb']} GB (RAM Range: {storage_config.get('matched_ram_range', 'N/A')})")
        elif storage_config['type'] == 'NON_HANA_DB':
            print(f"On-Prem Disk: {storage_config['input_disk_gb']:.0f} GB")
            print(f"Growth Factor: {storage_config['growth_factor']*100:.0f}% -> Required: {storage_config['required_disk_gb']:.0f} GB")
            print(f"Database: {result['database_type']} | Azure VM: vCPU: {storage_config.get('vcpu', 'N/A')} | RAM: {storage_config.get('ram_gb', 'N/A')} GB")
        else:  # APP_SERVER
            print(f"On-Prem Disk: {storage_config.get('input_disk_gb', 0):.0f} GB")
            print(f"Azure VM: vCPU: {storage_config['vcpu']} | RAM: {storage_config['ram_gb']} GB")
            print(f"Base Config: {storage_config['base_config_total_gb']} GB")

        print("-" * 120)
        print("Storage Configuration:")

        # Print disk breakdown with costs
        for disk_cost in cost_breakdown['disk_costs']:
            mount = disk_cost['mount_point'].replace('_', ' ').title()
            spec = disk_cost['spec']
            size = disk_cost['size_gb']

            # Use 3Y RI pricing for display
            if disk_cost.get('total_cost_ri_3y') is not None:
                cost_str = f"${disk_cost['total_cost_ri_3y']:.2f}/month (3Y RI)"
            elif disk_cost.get('total_cost_payg') is not None:
                cost_str = f"${disk_cost['total_cost_payg']:.2f}/month (PAYG)"
            else:
                cost_str = "Pricing N/A"

            print(f"  {mount:15s} {spec:15s} ({size:6.0f} GB) - {cost_str}")

        # Print total cost (prefer 3Y RI, fallback to PAYG)
        if cost_breakdown.get('total_monthly_cost_ri_3y') is not None:
            print(f"\n  TOTAL STORAGE COST: ${cost_breakdown['total_monthly_cost_ri_3y']:.2f}/month (3Y RI)")
        elif cost_breakdown.get('total_monthly_cost_payg') is not None:
            print(f"\n  TOTAL STORAGE COST: ${cost_breakdown['total_monthly_cost_payg']:.2f}/month (PAYG)")
        else:
            print(f"\n  TOTAL STORAGE COST: Pricing data not available")

        print()

    print("=" * 120 + "\n")

    # CSV export
    import os
    os.makedirs('output', exist_ok=True)
    csv_file = 'output/storage_mapping_with_pricing.csv'

    with open(csv_file, 'w', newline='', encoding='utf-8') as f:
        fieldnames = ['row_id', 'vm_name', 'database_type', 'environment', 'region', 'is_dr', 'quantity', 'storage_type',
                     'on_prem_disk_gb', 'provisioned_storage_gb', 'growth_factor',
                     'azure_vm_sku', 'vcpu', 'ram_gb',
                     'disk_configuration',
                     'unit_monthly_cost_payg', 'unit_monthly_cost_ri_1y', 'unit_monthly_cost_ri_3y',
                     'total_monthly_cost_payg', 'total_monthly_cost_ri_1y', 'total_monthly_cost_ri_3y',
                     'pricing_available']
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for result in results:
            storage_config = result['storage_config']
            cost_breakdown = result['cost_breakdown']

            # Build disk configuration string (using 3Y RI pricing for display)
            disk_config_parts = []
            for disk_cost in cost_breakdown['disk_costs']:
                mount = disk_cost['mount_point']
                spec = disk_cost['spec']
                size = disk_cost['size_gb']
                cost = disk_cost.get('total_cost_ri_3y')  # Use 3Y RI for display
                if cost:
                    disk_config_parts.append(f"{mount}:{spec}:{size}GB:${cost:.2f}")
                else:
                    disk_config_parts.append(f"{mount}:{spec}:{size}GB:N/A")

            disk_config_str = " | ".join(disk_config_parts)

            # Calculate total provisioned storage based on VM type
            if storage_config['type'] == 'HANA':
                provisioned_storage_gb = storage_config.get('matched_config_total_gb', 'N/A')
            else:
                # For NON_HANA_DB and APP_SERVER, sum all disk sizes
                total_provisioned = sum(disk_cost['size_gb'] for disk_cost in cost_breakdown['disk_costs'])
                provisioned_storage_gb = total_provisioned if total_provisioned > 0 else 'N/A'

            # Check if any pricing tier is available
            has_pricing = (cost_breakdown.get('total_monthly_cost_payg') is not None or
                          cost_breakdown.get('total_monthly_cost_ri_1y') is not None or
                          cost_breakdown.get('total_monthly_cost_ri_3y') is not None)

            # Get quantity from result
            quantity = result.get('quantity', 1)

            row = {
                'row_id': result['row_id'],
                'vm_name': result['vm_name'],
                'database_type': result['database_type'] if result['database_type'] else 'N/A',
                'environment': result['environment'],
                'region': result.get('region', 'N/A'),
                'is_dr': 'Yes' if result.get('is_dr', False) else 'No',
                'quantity': quantity,
                'storage_type': storage_config['type'],
                'on_prem_disk_gb': storage_config.get('input_disk_gb', 'N/A'),
                'provisioned_storage_gb': provisioned_storage_gb,
                'growth_factor': storage_config.get('growth_factor', 'N/A'),
                'azure_vm_sku': result.get('azure_vm_sku', 'N/A'),
                'vcpu': storage_config.get('vcpu', 'N/A'),
                'ram_gb': storage_config.get('ram_gb', 'N/A'),
                'disk_configuration': disk_config_str if disk_config_str else 'ERROR',
                # Unit costs (per VM)
                'unit_monthly_cost_payg': f"{cost_breakdown['total_monthly_cost_payg']:.2f}" if cost_breakdown.get('total_monthly_cost_payg') else 'N/A',
                'unit_monthly_cost_ri_1y': f"{cost_breakdown['total_monthly_cost_ri_1y']:.2f}" if cost_breakdown.get('total_monthly_cost_ri_1y') else 'N/A',
                'unit_monthly_cost_ri_3y': f"{cost_breakdown['total_monthly_cost_ri_3y']:.2f}" if cost_breakdown.get('total_monthly_cost_ri_3y') else 'N/A',
                # Total costs (unit cost × quantity)
                'total_monthly_cost_payg': f"{cost_breakdown['total_monthly_cost_payg'] * quantity:.2f}" if cost_breakdown.get('total_monthly_cost_payg') else 'N/A',
                'total_monthly_cost_ri_1y': f"{cost_breakdown['total_monthly_cost_ri_1y'] * quantity:.2f}" if cost_breakdown.get('total_monthly_cost_ri_1y') else 'N/A',
                'total_monthly_cost_ri_3y': f"{cost_breakdown['total_monthly_cost_ri_3y'] * quantity:.2f}" if cost_breakdown.get('total_monthly_cost_ri_3y') else 'N/A',
                'pricing_available': 'Yes' if has_pricing else 'No'
            }
            writer.writerow(row)

    print(f"Results exported to: {csv_file}")
    print(f"Total VMs processed: {len(results)}")

    # Summary statistics (use 3Y RI pricing, fallback to PAYG)
    total_cost = sum(
        r['cost_breakdown'].get('total_monthly_cost_ri_3y') or
        r['cost_breakdown'].get('total_monthly_cost_payg') or 0
        for r in results
    )
    vms_with_pricing = sum(1 for r in results
                          if r['cost_breakdown'].get('total_monthly_cost_ri_3y') is not None or
                             r['cost_breakdown'].get('total_monthly_cost_payg') is not None)

    hana_count = sum(1 for r in results if r['storage_config']['type'] == 'HANA')
    non_hana_db_count = sum(1 for r in results if r['storage_config']['type'] == 'NON_HANA_DB')
    app_count = sum(1 for r in results if r['storage_config']['type'] == 'APP_SERVER')

    print(f"\nSummary:")
    print(f"  - HANA Database VMs: {hana_count}")
    print(f"  - Non-HANA Database VMs: {non_hana_db_count}")
    print(f"  - Application Server VMs: {app_count}")
    print(f"  - VMs with pricing data: {vms_with_pricing}")

    if vms_with_pricing > 0:
        print(f"\nCost Summary:")
        print(f"  - Total monthly storage cost: ${total_cost:.2f} USD/month")
        print(f"  - Total annual storage cost: ${total_cost * 12:.2f} USD/year")


def run(config_path, input_csv, vm_mapping_csv, output_csv, region=None, secondary_region=None, currency=None, growth_factor=None):
    """
    Parameterized execution function for storage mapping

    Args:
        config_path: Path to storage mapping config JSON
        input_csv: Path to extracted infrastructure CSV
        vm_mapping_csv: Path to VM mapping results CSV
        output_csv: Path to output CSV file
        region: Azure region (optional override)
        secondary_region: Secondary region for DR environments (optional)
        currency: Currency code (optional override)
        growth_factor: Storage growth factor (optional override)

    Returns:
        list: results list with storage configurations
    """
    print("Starting Storage Mapper with Pricing Integration...")
    print("-" * 120)

    print(f"\nLoading configuration from: {config_path}")
    config = load_storage_config(config_path)

    # Apply overrides if provided
    if region:
        config['configuration']['region'] = region
    if currency:
        config['configuration']['currency'] = currency
    if growth_factor:
        config['configuration']['default_growth_factor_non_hana_db'] = growth_factor

    final_region = config['configuration'].get('region', 'northeurope')
    final_currency = config['configuration'].get('currency', 'USD')

    print(f"Configuration loaded:")
    print(f"  - Primary Region: {final_region}")
    if secondary_region:
        print(f"  - Secondary Region (DR): {secondary_region}")
    print(f"  - Currency: {final_currency}")
    print(f"  - Non-HANA DB Growth Factor: {config['configuration']['default_growth_factor_non_hana_db']*100:.0f}%")

    print(f"\nLoading VM input data from: {input_csv}")
    vm_data_list = load_vm_input_data(input_csv)
    print(f"Loaded {len(vm_data_list)} VMs")

    print(f"\nLoading VM mapping results from: {vm_mapping_csv}")
    vm_mappings = load_vm_mapping_results(vm_mapping_csv)
    print(f"Loaded {len(vm_mappings)} VM mappings")

    # Initialize pricing APIs
    print(f"\nInitializing Azure Storage Pricing API...")
    pricing_api = AzureStoragePricingAPI(region=final_region, currency=final_currency)
    print(f"Primary Pricing API ready for region: {final_region}")

    # Initialize secondary pricing API for DR if specified
    secondary_pricing_api = None
    if secondary_region:
        secondary_pricing_api = AzureStoragePricingAPI(region=secondary_region, currency=final_currency)
        print(f"Secondary Pricing API ready for DR region: {secondary_region}")
    print()

    # Process each VM
    results = []

    for idx, vm_data in enumerate(vm_data_list, 1):
        print(f"Processing VM {idx}/{len(vm_data_list)}: {vm_data.vm_name}...", end='\r')

        # Determine if this is a DR environment (only in run(), not main())
        is_dr_environment = False
        vm_pricing_api = pricing_api if 'pricing_api' in locals() else None
        vm_region = config['configuration'].get('region', 'northeurope')

        # Check if secondary_pricing_api exists (only in run() function)
        if 'secondary_pricing_api' in locals() and 'secondary_region' in locals():
            if vm_data.environment:
                env_lower = vm_data.environment.lower()
                if 'dr' in env_lower or 'disaster' in env_lower or env_lower == 'dr':
                    is_dr_environment = True
                    if secondary_region and secondary_pricing_api:
                        vm_pricing_api = secondary_pricing_api
                        vm_region = secondary_region
                        print(f"  [DR] Using secondary region: {secondary_region} for {vm_data.vm_name}")

        # Get VM mapping if available (using row_id as PRIMARY KEY)
        vm_mapping = vm_mappings.get(vm_data.row_id)

        # CRITICAL: Skip storage calculation if VM mapping is not available (NO_MATCH rows)
        # This prevents calculating costs for incomplete/invalid rows that VM module couldn't map
        if vm_mapping is None:
            print(f"  [SKIP] No VM mapping for {vm_data.vm_name} (row_id={vm_data.row_id}) - VM was NO_MATCH")
            results.append({
                'row_id': vm_data.row_id,
                'vm_name': vm_data.vm_name,
                'database_type': vm_data.database_type,
                'environment': vm_data.environment,
                'region': vm_region,
                'is_dr': is_dr_environment,
                'quantity': vm_data.quantity,
                'azure_vm_sku': None,
                'storage_config': {'type': 'ERROR', 'error': 'No VM mapping available (VM was NO_MATCH)', 'disks': []},
                'cost_breakdown': {
                    'total_monthly_cost_payg': None,
                    'total_monthly_cost_ri_1y': None,
                    'total_monthly_cost_ri_3y': None,
                    'disk_costs': []
                }
            })
            continue

        # Map storage configuration with cost optimization (use appropriate pricing API)
        storage_config = map_storage_for_vm(vm_data, vm_mapping, config, vm_pricing_api if vm_pricing_api else pricing_api)

        # Calculate costs (use appropriate pricing API)
        cost_breakdown = calculate_storage_cost(storage_config, vm_pricing_api if vm_pricing_api else pricing_api)

        results.append({
            'row_id': vm_data.row_id,
            'vm_name': vm_data.vm_name,
            'database_type': vm_data.database_type,
            'environment': vm_data.environment,
            'region': vm_region,
            'is_dr': is_dr_environment,
            'quantity': vm_data.quantity,
            'azure_vm_sku': vm_mapping.azure_sku if vm_mapping else None,
            'storage_config': storage_config,
            'cost_breakdown': cost_breakdown
        })

    print(" " * 80)  # Clear progress line
    print("\nProcessing complete!\n")

    # Generate output with custom CSV path
    import os
    os.makedirs(os.path.dirname(output_csv), exist_ok=True)
    _generate_output_custom(results, config, output_csv)

    return results


def _generate_output_custom(results, config, csv_file):
    """Modified generate_output that accepts custom CSV path"""
    region = config['configuration'].get('region', 'northeurope').upper()

    # Console output
    print("\n" + "=" * 120)
    print("STORAGE MAPPING & PRICING RESULTS")
    print(f"Region: {region} | Managed Disks (Monthly Rates)")
    print("=" * 120 + "\n")

    for result in results:
        vm_name = result['vm_name']
        storage_config = result['storage_config']
        cost_breakdown = result['cost_breakdown']

        print("=" * 120)
        print(f"VM: {vm_name}")
        print(f"Type: {storage_config['type']} | Environment: {result['environment']}")

        if 'error' in storage_config:
            print(f"ERROR: {storage_config['error']}")
            print()
            continue

        # Print storage details based on type
        if storage_config['type'] == 'HANA':
            print(f"Database: {result['database_type']}")
            print(f"Azure VM SKU: {storage_config.get('azure_vm_sku', 'N/A')} | vCPU: {storage_config.get('vcpu', 'N/A')} | RAM: {storage_config.get('ram_gb', 'N/A')} GB")
            print(f"Matched Storage Config: {storage_config['matched_config_total_gb']} GB (RAM Range: {storage_config.get('matched_ram_range', 'N/A')})")
        elif storage_config['type'] == 'NON_HANA_DB':
            print(f"On-Prem Disk: {storage_config['input_disk_gb']:.0f} GB")
            print(f"Growth Factor: {storage_config['growth_factor']*100:.0f}% -> Required: {storage_config['required_disk_gb']:.0f} GB")
            print(f"Database: {result['database_type']} | Azure VM: vCPU: {storage_config.get('vcpu', 'N/A')} | RAM: {storage_config.get('ram_gb', 'N/A')} GB")
        else:  # APP_SERVER
            print(f"On-Prem Disk: {storage_config.get('input_disk_gb', 0):.0f} GB")
            print(f"Azure VM: vCPU: {storage_config['vcpu']} | RAM: {storage_config['ram_gb']} GB")
            print(f"Base Config: {storage_config['base_config_total_gb']} GB")

        print("-" * 120)
        print("Storage Configuration:")

        # Print disk breakdown with costs
        for disk_cost in cost_breakdown['disk_costs']:
            mount = disk_cost['mount_point'].replace('_', ' ').title()
            spec = disk_cost['spec']
            size = disk_cost['size_gb']

            # Use 3Y RI pricing for display
            if disk_cost.get('total_cost_ri_3y') is not None:
                cost_str = f"${disk_cost['total_cost_ri_3y']:.2f}/month (3Y RI)"
            elif disk_cost.get('total_cost_payg') is not None:
                cost_str = f"${disk_cost['total_cost_payg']:.2f}/month (PAYG)"
            else:
                cost_str = "Pricing N/A"

            print(f"  {mount:15s} {spec:15s} ({size:6.0f} GB) - {cost_str}")

        # Print total cost (prefer 3Y RI, fallback to PAYG)
        if cost_breakdown.get('total_monthly_cost_ri_3y') is not None:
            print(f"\n  TOTAL STORAGE COST: ${cost_breakdown['total_monthly_cost_ri_3y']:.2f}/month (3Y RI)")
        elif cost_breakdown.get('total_monthly_cost_payg') is not None:
            print(f"\n  TOTAL STORAGE COST: ${cost_breakdown['total_monthly_cost_payg']:.2f}/month (PAYG)")
        else:
            print(f"\n  TOTAL STORAGE COST: Pricing data not available")

        print()

    print("=" * 120 + "\n")

    # CSV export
    with open(csv_file, 'w', newline='', encoding='utf-8') as f:
        fieldnames = ['row_id', 'vm_name', 'database_type', 'environment', 'region', 'is_dr', 'quantity', 'storage_type',
                     'on_prem_disk_gb', 'provisioned_storage_gb', 'growth_factor',
                     'azure_vm_sku', 'vcpu', 'ram_gb',
                     'disk_configuration',
                     'unit_monthly_cost_payg', 'unit_monthly_cost_ri_1y', 'unit_monthly_cost_ri_3y',
                     'total_monthly_cost_payg', 'total_monthly_cost_ri_1y', 'total_monthly_cost_ri_3y',
                     'pricing_available']
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for result in results:
            storage_config = result['storage_config']
            cost_breakdown = result['cost_breakdown']

            # Build disk configuration string (using 3Y RI pricing for display)
            disk_config_parts = []
            for disk_cost in cost_breakdown['disk_costs']:
                mount = disk_cost['mount_point']
                spec = disk_cost['spec']
                size = disk_cost['size_gb']
                cost = disk_cost.get('total_cost_ri_3y')  # Use 3Y RI for display
                if cost:
                    disk_config_parts.append(f"{mount}:{spec}:{size}GB:${cost:.2f}")
                else:
                    disk_config_parts.append(f"{mount}:{spec}:{size}GB:N/A")

            disk_config_str = " | ".join(disk_config_parts)

            # Calculate total provisioned storage based on VM type
            if storage_config['type'] == 'HANA':
                provisioned_storage_gb = storage_config.get('matched_config_total_gb', 'N/A')
            else:
                # For NON_HANA_DB and APP_SERVER, sum all disk sizes
                total_provisioned = sum(disk_cost['size_gb'] for disk_cost in cost_breakdown['disk_costs'])
                provisioned_storage_gb = total_provisioned if total_provisioned > 0 else 'N/A'

            # Check if any pricing tier is available
            has_pricing = (cost_breakdown.get('total_monthly_cost_payg') is not None or
                          cost_breakdown.get('total_monthly_cost_ri_1y') is not None or
                          cost_breakdown.get('total_monthly_cost_ri_3y') is not None)

            # Get quantity from result
            quantity = result.get('quantity', 1)

            row = {
                'row_id': result['row_id'],
                'vm_name': result['vm_name'],
                'database_type': result['database_type'] if result['database_type'] else 'N/A',
                'environment': result['environment'],
                'region': result.get('region', 'N/A'),
                'is_dr': 'Yes' if result.get('is_dr', False) else 'No',
                'quantity': quantity,
                'storage_type': storage_config['type'],
                'on_prem_disk_gb': storage_config.get('input_disk_gb', 'N/A'),
                'provisioned_storage_gb': provisioned_storage_gb,
                'growth_factor': storage_config.get('growth_factor', 'N/A'),
                'azure_vm_sku': result.get('azure_vm_sku', 'N/A'),
                'vcpu': storage_config.get('vcpu', 'N/A'),
                'ram_gb': storage_config.get('ram_gb', 'N/A'),
                'disk_configuration': disk_config_str if disk_config_str else 'ERROR',
                # Unit costs (per VM)
                'unit_monthly_cost_payg': f"{cost_breakdown['total_monthly_cost_payg']:.2f}" if cost_breakdown.get('total_monthly_cost_payg') else 'N/A',
                'unit_monthly_cost_ri_1y': f"{cost_breakdown['total_monthly_cost_ri_1y']:.2f}" if cost_breakdown.get('total_monthly_cost_ri_1y') else 'N/A',
                'unit_monthly_cost_ri_3y': f"{cost_breakdown['total_monthly_cost_ri_3y']:.2f}" if cost_breakdown.get('total_monthly_cost_ri_3y') else 'N/A',
                # Total costs (unit cost × quantity)
                'total_monthly_cost_payg': f"{cost_breakdown['total_monthly_cost_payg'] * quantity:.2f}" if cost_breakdown.get('total_monthly_cost_payg') else 'N/A',
                'total_monthly_cost_ri_1y': f"{cost_breakdown['total_monthly_cost_ri_1y'] * quantity:.2f}" if cost_breakdown.get('total_monthly_cost_ri_1y') else 'N/A',
                'total_monthly_cost_ri_3y': f"{cost_breakdown['total_monthly_cost_ri_3y'] * quantity:.2f}" if cost_breakdown.get('total_monthly_cost_ri_3y') else 'N/A',
                'pricing_available': 'Yes' if has_pricing else 'No'
            }
            writer.writerow(row)

    print(f"Results exported to: {csv_file}")
    print(f"Total VMs processed: {len(results)}")

    # Summary statistics (use 3Y RI pricing, fallback to PAYG)
    total_cost = sum(
        r['cost_breakdown'].get('total_monthly_cost_ri_3y') or
        r['cost_breakdown'].get('total_monthly_cost_payg') or 0
        for r in results
    )
    vms_with_pricing = sum(1 for r in results
                          if r['cost_breakdown'].get('total_monthly_cost_ri_3y') is not None or
                             r['cost_breakdown'].get('total_monthly_cost_payg') is not None)

    hana_count = sum(1 for r in results if r['storage_config']['type'] == 'HANA')
    non_hana_db_count = sum(1 for r in results if r['storage_config']['type'] == 'NON_HANA_DB')
    app_count = sum(1 for r in results if r['storage_config']['type'] == 'APP_SERVER')

    print(f"\nSummary:")
    print(f"  - HANA Database VMs: {hana_count}")
    print(f"  - Non-HANA Database VMs: {non_hana_db_count}")
    print(f"  - Application Server VMs: {app_count}")
    print(f"  - VMs with pricing data: {vms_with_pricing}")

    if vms_with_pricing > 0:
        print(f"\nCost Summary:")
        print(f"  - Total monthly storage cost: ${total_cost:.2f} USD/month")
        print(f"  - Total annual storage cost: ${total_cost * 12:.2f} USD/year")


def main():
    """Main execution function"""
    print("Starting Storage Mapper with Pricing Integration...")
    print("-" * 120)

    # File paths
    config_path = "data/storage_mapping_config.json"
    input_csv = "data/extracted_infrastructure.csv"
    vm_mapping_csv = "output/mapping_results_with_pricing.csv"

    print(f"\nLoading configuration from: {config_path}")
    config = load_storage_config(config_path)

    region = config['configuration'].get('region', 'northeurope')
    currency = config['configuration'].get('currency', 'USD')

    print(f"Configuration loaded:")
    print(f"  - Region: {region}")
    print(f"  - Currency: {currency}")
    print(f"  - Non-HANA DB Growth Factor: {config['configuration']['default_growth_factor_non_hana_db']*100:.0f}%")

    print(f"\nLoading VM input data from: {input_csv}")
    vm_data_list = load_vm_input_data(input_csv)
    print(f"Loaded {len(vm_data_list)} VMs")

    print(f"\nLoading VM mapping results from: {vm_mapping_csv}")
    vm_mappings = load_vm_mapping_results(vm_mapping_csv)
    print(f"Loaded {len(vm_mappings)} VM mappings")

    # Initialize pricing API
    print(f"\nInitializing Azure Storage Pricing API...")
    pricing_api = AzureStoragePricingAPI(region=region, currency=currency)
    print("Pricing API ready\n")

    # Process each VM
    results = []

    for idx, vm_data in enumerate(vm_data_list, 1):
        print(f"Processing VM {idx}/{len(vm_data_list)}: {vm_data.vm_name}...", end='\r')

        # Determine if this is a DR environment (only in run(), not main())
        is_dr_environment = False
        vm_pricing_api = pricing_api if 'pricing_api' in locals() else None
        vm_region = config['configuration'].get('region', 'northeurope')

        # Check if secondary_pricing_api exists (only in run() function)
        if 'secondary_pricing_api' in locals() and 'secondary_region' in locals():
            if vm_data.environment:
                env_lower = vm_data.environment.lower()
                if 'dr' in env_lower or 'disaster' in env_lower or env_lower == 'dr':
                    is_dr_environment = True
                    if secondary_region and secondary_pricing_api:
                        vm_pricing_api = secondary_pricing_api
                        vm_region = secondary_region
                        print(f"  [DR] Using secondary region: {secondary_region} for {vm_data.vm_name}")

        # Get VM mapping if available (using row_id as PRIMARY KEY)
        vm_mapping = vm_mappings.get(vm_data.row_id)

        # CRITICAL: Skip storage calculation if VM mapping is not available (NO_MATCH rows)
        # This prevents calculating costs for incomplete/invalid rows that VM module couldn't map
        if vm_mapping is None:
            print(f"  [SKIP] No VM mapping for {vm_data.vm_name} (row_id={vm_data.row_id}) - VM was NO_MATCH")
            results.append({
                'row_id': vm_data.row_id,
                'vm_name': vm_data.vm_name,
                'database_type': vm_data.database_type,
                'environment': vm_data.environment,
                'region': vm_region,
                'is_dr': is_dr_environment,
                'quantity': vm_data.quantity,
                'azure_vm_sku': None,
                'storage_config': {'type': 'ERROR', 'error': 'No VM mapping available (VM was NO_MATCH)', 'disks': []},
                'cost_breakdown': {
                    'total_monthly_cost_payg': None,
                    'total_monthly_cost_ri_1y': None,
                    'total_monthly_cost_ri_3y': None,
                    'disk_costs': []
                }
            })
            continue

        # Map storage configuration with cost optimization (use appropriate pricing API)
        storage_config = map_storage_for_vm(vm_data, vm_mapping, config, vm_pricing_api if vm_pricing_api else pricing_api)

        # Calculate costs (use appropriate pricing API)
        cost_breakdown = calculate_storage_cost(storage_config, vm_pricing_api if vm_pricing_api else pricing_api)

        results.append({
            'row_id': vm_data.row_id,
            'vm_name': vm_data.vm_name,
            'database_type': vm_data.database_type,
            'environment': vm_data.environment,
            'region': vm_region,
            'is_dr': is_dr_environment,
            'quantity': vm_data.quantity,
            'azure_vm_sku': vm_mapping.azure_sku if vm_mapping else None,
            'storage_config': storage_config,
            'cost_breakdown': cost_breakdown
        })

    print(" " * 80)  # Clear progress line
    print("\nProcessing complete!\n")

    # Generate output
    generate_output(results, config)


if __name__ == "__main__":
    main()
