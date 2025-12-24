"""
SAP VM to Azure SKU Mapper with Pricing Integration
A domain-aware rules-based system for recommending Azure SAP-certified SKUs with pricing

New Features:
- Azure Retail Prices API integration
- Region-specific SKU filtering (default: North Europe)
- 3-year Reserved Instance pricing with monthly payments
- Monthly cost estimates in recommendations
"""

import csv
import json
import requests
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from urllib.parse import urlencode


# Configuration
DEFAULT_REGION = "northeurope"
RESERVED_INSTANCE_TERM = "3 Years"
CURRENCY = "USD"

# M-Series Cost Optimization Flag
# When enabled, applies cost-efficiency penalty to expensive M-series HANA VMs
# Prevents selecting VMs that are >1.5x more expensive than cheaper alternatives with similar RAM
ENABLE_M_SERIES_COST_OPTIMIZATION = True  # Set to False to disable

# Global variable to store loaded licensing costs
_OS_LICENSING_DATA = None


def load_os_licensing_costs(json_path: str = "data/os_licensing_costs.json") -> Dict:
    """
    Load OS licensing costs from JSON configuration file

    Args:
        json_path: Path to the JSON file containing OS licensing costs

    Returns:
        Dictionary containing licensing cost data
    """
    global _OS_LICENSING_DATA

    if _OS_LICENSING_DATA is not None:
        return _OS_LICENSING_DATA

    try:
        with open(json_path, 'r') as f:
            _OS_LICENSING_DATA = json.load(f)
        return _OS_LICENSING_DATA
    except FileNotFoundError:
        print(f"Warning: OS licensing costs file not found at {json_path}")
        print("Using default free Linux pricing (0.0 per vCPU)")
        _OS_LICENSING_DATA = {"licensing_costs": {}}
        return _OS_LICENSING_DATA
    except json.JSONDecodeError as e:
        print(f"Error: Failed to parse JSON file {json_path}: {e}")
        print("Using default free Linux pricing (0.0 per vCPU)")
        _OS_LICENSING_DATA = {"licensing_costs": {}}
        return _OS_LICENSING_DATA


def get_licensing_details(os_name: str) -> Dict:
    """
    Get licensing details for a given OS

    Args:
        os_name: Operating system name from on-premise VM

    Returns:
        Dict with 'is_flat_fee' (bool), 'flat_cost' (float), 'cost_per_vcpu' (float)
    """
    if not os_name:
        return {'is_flat_fee': False, 'flat_cost': 0.0, 'cost_per_vcpu': 0.0}

    os_lower = os_name.lower().strip()
    # Normalize: replace spaces with underscores for matching
    os_normalized = os_lower.replace(' ', '_')

    # Load licensing costs from JSON
    licensing_data = load_os_licensing_costs()
    licensing_costs = licensing_data.get("licensing_costs", {})

    # Try to find matching OS type
    matched_details = None

    # Try exact match first (check main keys with normalization)
    for os_type, details in licensing_costs.items():
        if os_type == os_normalized or os_type == os_lower:
            matched_details = details
            break

        # Check aliases
        for alias in details.get("aliases", []):
            if alias.lower() == os_lower:
                matched_details = details
                break

        if matched_details:
            break

    # Try partial matches if no exact match
    if not matched_details:
        for os_type, details in licensing_costs.items():
            if os_type in os_normalized or os_type in os_lower:
                matched_details = details
                break

            for alias in details.get("aliases", []):
                if alias.lower() in os_lower:
                    matched_details = details
                    break

            if matched_details:
                break

    # Return details if found
    if matched_details:
        return {
            'is_flat_fee': matched_details.get('is_flat_fee', False),
            'flat_cost': matched_details.get('flat_cost_per_vm', 0.0),
            'cost_per_vcpu': matched_details.get('cost_per_vcpu', 0.0)
        }

    # Default to free Linux
    return {'is_flat_fee': False, 'flat_cost': 0.0, 'cost_per_vcpu': 0.0}


def get_licensing_cost_per_vcpu(os_name: str) -> float:
    """
    Get monthly licensing cost per vCPU for a given OS (legacy function for backward compatibility)

    Args:
        os_name: Operating system name from on-premise VM

    Returns:
        Monthly licensing cost per vCPU in USD
    """
    details = get_licensing_details(os_name)
    return details['cost_per_vcpu']


@dataclass
class OnPremVM:
    """Represents an on-premise VM"""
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
class AzureSKU:
    """Represents an Azure VM SKU"""
    sku_name: str
    vcpu: int
    ram_gb: int
    series: str
    generation: str
    os_support: List[str]
    workload_types: List[str]
    retired: bool


@dataclass
class Recommendation:
    """Represents a SKU recommendation with pricing breakdown for all tiers"""
    sku: AzureSKU
    score: float
    confidence: str
    reasoning: str
    # Compute costs for all three pricing tiers
    compute_cost_payg: Optional[float] = None
    compute_cost_ri_1y: Optional[float] = None
    compute_cost_ri_3y: Optional[float] = None
    # Licensing cost (same for all tiers)
    licensing_cost: Optional[float] = None
    # Total costs for all three pricing tiers
    total_cost_payg: Optional[float] = None
    total_cost_ri_1y: Optional[float] = None
    total_cost_ri_3y: Optional[float] = None
    # Metadata
    pricing_available: bool = False  # True if at least one pricing tier is available
    fallback_reason: Optional[str] = None  # Reason if this is a fallback choice


class AzurePricingAPI:
    """Interface to Azure Retail Prices API"""

    BASE_URL = "https://prices.azure.com/api/retail/prices"

    def __init__(self, region: str = DEFAULT_REGION, currency: str = CURRENCY):
        self.region = region
        self.currency = currency
        self.price_cache = {}
        self.license_cache = {}  # Cache for licensing costs

    def get_sku_pricing(self, sku_name: str, os_type: str = "Linux") -> Tuple[Optional[float], str]:
        """
        Get 3-year Reserved Instance monthly pricing for a SKU (COMPUTE COST ONLY)

        Args:
            sku_name: Azure SKU name (e.g., "Standard_M32ts")
            os_type: Operating system (Linux or Windows)

        Returns:
            Tuple of (Monthly compute cost in USD or None, pricing source)
            Pricing source: "Actual_3Y_RI", "Estimated_from_Consumption", "Linux_RI_for_Windows", or "Not_Available"
        """
        cache_key = f"{sku_name}_{os_type}_{self.region}"

        # Check cache first
        if cache_key in self.price_cache:
            return self.price_cache[cache_key]

        try:
            # For Windows VMs, first try to get Linux RI pricing (compute cost is same)
            if os_type.lower() == "windows":
                linux_price, linux_source = self._get_pricing_for_os(sku_name, "Linux")
                if linux_price is not None and linux_source == "Actual_3Y_RI":
                    result = (linux_price, "Linux_RI_for_Windows")
                    self.price_cache[cache_key] = result
                    return result
                # If no Linux RI found, fall through to Windows pricing logic

            # Get pricing for the specified OS
            price, source = self._get_pricing_for_os(sku_name, os_type)
            result = (price, source)
            self.price_cache[cache_key] = result
            return result

        except Exception as e:
            # Silently cache failures to avoid spam
            result = (None, "Not_Available")
            self.price_cache[cache_key] = result
            return result

    def _get_pricing_for_os(self, sku_name: str, os_type: str) -> Tuple[Optional[float], str]:
        """
        Internal method to get pricing for a specific OS type

        Args:
            sku_name: Azure SKU name
            os_type: Operating system (Linux or Windows)

        Returns:
            Tuple of (Monthly cost or None, pricing source)
        """
        try:
            # Build filter to get all pricing for this SKU
            filters = [
                f"serviceName eq 'Virtual Machines'",
                f"armRegionName eq '{self.region}'",
                f"armSkuName eq '{sku_name}'"
            ]

            filter_string = " and ".join(filters)

            params = {
                "currencyCode": self.currency,
                "$filter": filter_string
            }

            response = requests.get(self.BASE_URL, params=params, timeout=10)
            response.raise_for_status()

            data = response.json()

            # Strategy: Look for 3-year RI first, then fall back to consumption + estimate
            ri_3y_price = None
            consumption_price = None

            if data.get('Items'):
                for item in data['Items']:
                    product_name = item.get('productName', '').lower()

                    # Match OS type
                    if os_type.lower() == "windows":
                        if 'windows' not in product_name:
                            continue
                    else:
                        if 'windows' in product_name:
                            continue

                    reservation_term = item.get('reservationTerm')
                    retail_price = item.get('retailPrice')

                    if not retail_price:
                        continue

                    # Look for 3-year Reserved Instance pricing
                    if reservation_term == '3 Years':
                        # RI price is total upfront cost for 3 years
                        # Convert to monthly: total / 36 months
                        ri_3y_price = retail_price / 36.0
                        break  # Found 3Y RI, use it

                    # Also capture consumption pricing as fallback
                    if reservation_term is None and consumption_price is None:
                        # Hourly consumption price
                        consumption_price = retail_price

            # Use actual 3Y RI price if found
            if ri_3y_price is not None:
                return (ri_3y_price, "Actual_3Y_RI")

            # Fallback: Estimate from consumption pricing
            if consumption_price is not None:
                # Monthly = hourly * 730 hours
                # Estimate 3Y RI as 60% of consumption (40% discount)
                monthly_payg = consumption_price * 730
                estimated_ri_3y = monthly_payg * 0.60
                return (estimated_ri_3y, "Estimated_from_Consumption")

            # No pricing found
            return (None, "Not_Available")

        except Exception as e:
            return (None, "Not_Available")

    def get_sku_pricing_all_tiers(self, sku_name: str, os_type: str = "Linux") -> Dict[str, Optional[float]]:
        """
        Get ALL pricing tiers (PAYG, 1Y RI, 3Y RI) for a SKU

        Args:
            sku_name: Azure SKU name (e.g., "Standard_M32ts")
            os_type: Operating system (Linux or Windows)

        Returns:
            Dict with keys 'payg', 'ri_1y', 'ri_3y' containing monthly costs in USD
            Values are None if pricing not available for that tier
        """
        cache_key = f"{sku_name}_{os_type}_{self.region}_all_tiers"

        # Check cache first
        if cache_key in self.price_cache:
            return self.price_cache[cache_key]

        try:
            # For Windows VMs, try to get Linux RI pricing first (compute cost is same)
            if os_type.lower() == "windows":
                linux_pricing = self._fetch_all_tiers_for_os(sku_name, "Linux")
                # If Linux has valid pricing, use it for compute cost
                if linux_pricing['payg'] is not None or linux_pricing['ri_1y'] is not None or linux_pricing['ri_3y'] is not None:
                    result = linux_pricing
                    self.price_cache[cache_key] = result
                    return result
                # If no Linux pricing found, fall through to Windows pricing logic

            # Get pricing for the specified OS
            pricing = self._fetch_all_tiers_for_os(sku_name, os_type)
            self.price_cache[cache_key] = pricing
            return pricing

        except Exception as e:
            # Return all None on error
            result = {'payg': None, 'ri_1y': None, 'ri_3y': None}
            self.price_cache[cache_key] = result
            return result

    def _fetch_all_tiers_for_os(self, sku_name: str, os_type: str) -> Dict[str, Optional[float]]:
        """
        Internal method to fetch all pricing tiers for a specific OS type

        Args:
            sku_name: Azure SKU name
            os_type: Operating system (Linux or Windows)

        Returns:
            Dict with 'payg', 'ri_1y', 'ri_3y' keys
        """
        result = {
            'payg': None,
            'ri_1y': None,
            'ri_3y': None
        }

        try:
            # Build filter to get all pricing for this SKU
            filters = [
                f"serviceName eq 'Virtual Machines'",
                f"armRegionName eq '{self.region}'",
                f"armSkuName eq '{sku_name}'"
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
                for item in data['Items']:
                    product_name = item.get('productName', '').lower()
                    sku_name_api = item.get('skuName', '').lower()

                    # Match OS type
                    if os_type.lower() == "windows":
                        if 'windows' not in product_name:
                            continue
                    else:
                        if 'windows' in product_name:
                            continue

                    reservation_term = item.get('reservationTerm')
                    retail_price = item.get('retailPrice')

                    if not retail_price:
                        continue

                    # IMPORTANT: Azure API pricing format varies by reservation term!
                    # - PAYG (no reservation): Returns HOURLY rate (multiply by 730)
                    # - 1Y/3Y RI: Returns TOTAL UPFRONT COST (divide by months)
                    # Note: API misleadingly labels all as "1 Hour" unit!

                    if reservation_term == '3 Years':
                        # retail_price is total 3-year cost, convert to monthly
                        result['ri_3y'] = retail_price / 36.0
                    elif reservation_term == '1 Year':
                        # retail_price is total 1-year cost, convert to monthly
                        result['ri_1y'] = retail_price / 12.0
                    elif reservation_term is None:
                        # CRITICAL: Exclude Spot and Low Priority pricing for PAYG!
                        # We want regular on-demand pricing, not discounted spot instances
                        if 'spot' in sku_name_api or 'low priority' in sku_name_api:
                            continue
                        # retail_price is hourly rate, convert to monthly
                        # Only use if we don't have a price yet (prefer first regular pricing)
                        if result['payg'] is None:
                            result['payg'] = retail_price * 730

            return result

        except Exception as e:
            return result

    def get_os_licensing_cost(self, os_type: str, vcpu: int) -> float:
        """
        Get OS licensing cost per month from Azure Pricing API

        Uses hybrid approach:
        - Windows & RHEL: Fetch from API with interpolation
        - SUSE: Hardcoded tiered pricing with cap

        Args:
            os_type: Operating system type (Windows, RHEL, SUSE, etc.)
            vcpu: Number of vCPUs

        Returns:
            Monthly licensing cost in USD
        """
        # Normalize OS type
        os_lower = os_type.lower()

        # Check cache first
        cache_key = f"{os_type}_{vcpu}"
        if cache_key in self.license_cache:
            return self.license_cache[cache_key]

        cost = 0.0

        try:
            # SUSE - Use hardcoded tiered + capped pricing (API data incomplete)
            # Handle both "SUSE" and "SLES" (SUSE Linux Enterprise Server abbreviation)
            if 'suse' in os_lower or 'sles' in os_lower:
                cost = self._get_suse_licensing_cost(os_type, vcpu)

            # Windows & RHEL - Fetch from API
            elif 'windows' in os_lower or 'rhel' in os_lower or 'red hat' in os_lower:
                cost = self._fetch_licensing_cost_from_api(os_type, vcpu)

            # Linux (Ubuntu, Debian, etc.) - Free
            else:
                cost = 0.0

            # Cache the result
            self.license_cache[cache_key] = cost
            return cost

        except Exception as e:
            print(f"[WARNING] Failed to get licensing cost for {os_type}: {e}")
            # Return 0 on error (better than failing)
            return 0.0

    def _get_suse_licensing_cost(self, os_type: str, vcpu: int) -> float:
        """
        Get SUSE licensing cost using hardcoded tiered pricing

        SUSE has unique pricing structure:
        - Standard SUSE: $0 (BYOL)
        - SUSE for SAP + 24/7 Support: Tiered with cap at $299.30

        Args:
            os_type: SUSE variant
            vcpu: Number of vCPUs

        Returns:
            Monthly cost in USD
        """
        os_lower = os_type.lower()

        # Check if it's SUSE for SAP
        if 'sap' in os_lower:
            # SUSE Linux Enterprise for SAP + 24/7 Support
            # Tiered pricing with cap
            if vcpu <= 2:
                return 124.10
            elif vcpu <= 4:
                return 248.20
            else:
                # 5+ vCPU - capped at $299.30
                return 299.30
        else:
            # Standard SUSE Linux Enterprise (BYOL or included)
            return 0.0

    def _fetch_licensing_cost_from_api(self, os_type: str, vcpu: int) -> float:
        """
        Fetch licensing cost from Azure Pricing API with interpolation

        Args:
            os_type: OS type (Windows, RHEL, etc.)
            vcpu: Number of vCPUs

        Returns:
            Monthly cost in USD
        """
        import re

        try:
            # Build filter for VM Licenses service
            filters = [
                f"serviceName eq 'Virtual Machines Licenses'"
            ]

            # Add OS-specific filter
            os_lower = os_type.lower()
            product_filter = None

            # Note: SUSE/SLES should not reach here (handled by hardcoded pricing)
            # but add safety check just in case
            if 'suse' in os_lower or 'sles' in os_lower:
                print(f"[WARNING] SUSE/SLES should use hardcoded pricing, not API")
                return 0.0

            if 'windows' in os_lower:
                product_filter = "contains(productName, 'Windows Server')"
            elif 'rhel' in os_lower or 'red hat' in os_lower:
                if 'sap' in os_lower:
                    product_filter = "contains(productName, 'RHEL for SAP')"
                else:
                    product_filter = "contains(productName, 'Red Hat Enterprise Linux')"

            if product_filter:
                filters.append(product_filter)

            filter_string = " and ".join(filters)

            params = {
                "currencyCode": self.currency,
                "$filter": filter_string
            }

            response = requests.get(self.BASE_URL, params=params, timeout=10)
            response.raise_for_status()

            data = response.json()
            items = data.get('Items', [])

            if not items:
                print(f"[WARNING] No licensing data found in API for {os_type}")
                return 0.0

            # Build tier -> price mapping
            tier_prices = {}
            for item in items:
                product_name = item.get('productName', '').lower()
                sku_name = item.get('skuName', '')
                reservation_term = item.get('reservationTerm')
                item_type = item.get('type', '')

                # Skip SQL Server licenses (we only want OS licenses)
                if 'sql' in product_name:
                    continue

                # Skip special Windows licenses (Burst, Azure Local, etc.)
                if 'windows' in os_lower:
                    if 'burst' in product_name or 'azure local' in product_name:
                        continue

                # For RHEL, skip SAP variants if we want base RHEL
                if 'rhel' in os_lower and 'sap' not in os_lower:
                    if 'sap' in product_name:
                        continue

                # IMPORTANT: Only use consumption (PAYG) pricing
                # License costs are the same for PAYG, 1Y RI, and 3Y RI
                # Discounts only apply to compute costs, not licensing
                if reservation_term is not None:
                    continue

                # Skip DevTest pricing (has $0 cost, meant for dev/test environments)
                if item_type == 'DevTestConsumption':
                    continue

                # Parse vCPU from SKU name (e.g., "24 vCPU VM", "1-2 vCPU VM")
                match = re.search(r'(\d+)(?:-(\d+))?\s*vCPU', sku_name, re.IGNORECASE)
                if match:
                    low = int(match.group(1))
                    high = int(match.group(2)) if match.group(2) else low
                    tier_vcpu = (low + high) / 2  # Midpoint for ranges
                    price_hourly = item.get('retailPrice', 0)
                    tier_prices[tier_vcpu] = price_hourly * 730  # Convert to monthly

            if not tier_prices:
                print(f"[WARNING] Could not parse vCPU tiers from licensing API for {os_type}")
                return 0.0

            # Find exact match
            if vcpu in tier_prices:
                return tier_prices[vcpu]

            # Interpolate between nearest tiers
            sorted_tiers = sorted(tier_prices.keys())

            lower_tier = None
            upper_tier = None

            for tier in sorted_tiers:
                if tier <= vcpu:
                    lower_tier = tier
                if tier >= vcpu and upper_tier is None:
                    upper_tier = tier

            # Linear interpolation
            if lower_tier and upper_tier and lower_tier != upper_tier:
                lower_price = tier_prices[lower_tier]
                upper_price = tier_prices[upper_tier]
                ratio = (vcpu - lower_tier) / (upper_tier - lower_tier)
                return lower_price + (upper_price - lower_price) * ratio
            elif lower_tier:
                # Use nearest lower tier
                return tier_prices[lower_tier]
            elif upper_tier:
                # Use nearest upper tier
                return tier_prices[upper_tier]

            return 0.0

        except Exception as e:
            print(f"[WARNING] Failed to fetch licensing from API for {os_type}: {e}")
            return 0.0

    def check_sku_availability(self, sku_name: str) -> bool:
        """
        Check if SKU is available in the specified region

        Args:
            sku_name: Azure SKU name

        Returns:
            True if available, False otherwise
        """
        try:
            filters = [
                f"serviceName eq 'Virtual Machines'",
                f"armRegionName eq '{self.region}'",
                f"armSkuName eq '{sku_name}'"
            ]

            filter_string = " and ".join(filters)
            params = {
                "currencyCode": self.currency,
                "$filter": filter_string
            }

            response = requests.get(self.BASE_URL, params=params, timeout=10)
            response.raise_for_status()

            data = response.json()
            return len(data.get('Items', [])) > 0

        except Exception as e:
            print(f"Warning: Could not check availability for {sku_name}: {e}")
            return True  # Assume available if check fails


def load_data(on_prem_csv: str, azure_json: str) -> Tuple[List[OnPremVM], List[AzureSKU]]:
    """
    Load on-premise VMs from CSV and Azure SKUs from JSON

    Args:
        on_prem_csv: Path to CSV file with on-premise VM data
        azure_json: Path to JSON file with Azure certified SKUs

    Returns:
        Tuple of (list of OnPremVM objects, list of AzureSKU objects)
    """
    on_prem_vms = []
    azure_skus = []

    # Load on-premise VMs
    with open(on_prem_csv, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                # Extract row_id (PRIMARY KEY for matching across modules)
                row_id = int(row['row_id']) if 'row_id' in row and row['row_id'].strip() else None
                if row_id is None:
                    print(f"Warning: Skipping row without row_id for VM {row.get('VM Name', 'Unknown')}")
                    continue

                cpu = float(row['CPU (cores/vCPU)']) if row['CPU (cores/vCPU)'].strip() else None
                ram = float(row['RAM (GB)']) if row['RAM (GB)'].strip() else None
                disk = float(row['Disk (GB)']) if row['Disk (GB)'].strip() else None

                # Extract quantity (default to 1 if not present or invalid)
                quantity = 1
                if 'Quantity' in row and row['Quantity'].strip():
                    try:
                        quantity = int(float(row['Quantity']))  # Convert to float first, then int
                    except (ValueError, TypeError):
                        quantity = 1

                vm = OnPremVM(
                    row_id=row_id,
                    vm_name=row['VM Name'],
                    cpu=cpu,
                    ram=ram,
                    disk=disk,
                    os=row['Operating System'],
                    database_type=row['Database Name / Type'].strip() if row['Database Name / Type'].strip() else None,
                    environment=row['Environment (Dev/UAT/Prod)'],
                    quantity=quantity
                )
                on_prem_vms.append(vm)
            except (ValueError, KeyError) as e:
                print(f"Warning: Skipping incomplete row for VM {row.get('VM Name', 'Unknown')}: {e}")

    # Load Azure SKUs
    with open(azure_json, 'r') as f:
        skus_data = json.load(f)
        for sku_data in skus_data:
            sku = AzureSKU(
                sku_name=sku_data['sku_name'],
                vcpu=sku_data['vcpu'],
                ram_gb=sku_data['ram_gb'],
                series=sku_data['series'],
                generation=sku_data['generation'],
                os_support=sku_data['os_support'],
                workload_types=sku_data['workload_types'],
                retired=sku_data['retired']
            )
            azure_skus.append(sku)

    return on_prem_vms, azure_skus


def classify_and_calculate(on_prem_vm: OnPremVM) -> Dict:
    """
    Classify workload and calculate required specs (like-to-like migration)

    Args:
        on_prem_vm: On-premise VM to classify

    Returns:
        Dict with required_vcpu, required_ram, preferred_series, workload_type, is_hana
    """
    # Rule 1: Workload Classification
    is_hana = False
    if on_prem_vm.database_type and 'HANA' in on_prem_vm.database_type.upper():
        workload = 'HANA_DATABASE'
        preferred_series = ['M-series', 'E-series']
        is_hana = True
    elif on_prem_vm.database_type and 'Oracle' in on_prem_vm.database_type:
        workload = 'DATABASE_SERVER'
        preferred_series = ['E-series', 'D-series']
    else:
        workload = 'APPLICATION_SERVER'
        preferred_series = ['D-series', 'E-series']

    # Rule 2: Generation Preference (prefer latest stable)
    if 'Production' in on_prem_vm.environment:
        generation_preference = 'v6'
    elif 'Development' in on_prem_vm.environment:
        generation_preference = 'v5'
    else:  # UAT
        generation_preference = 'v5'

    # Rule 3: Series Selection (refine based on workload + environment)
    if workload == 'HANA_DATABASE':
        # HANA requires M-series or E-series (memory-optimized)
        preferred_series = ['M-series', 'E-series']
    elif workload == 'DATABASE_SERVER' and 'Production' in on_prem_vm.environment:
        preferred_series = ['E-series', 'D-series']
    elif workload == 'DATABASE_SERVER':
        preferred_series = ['E-series', 'D-series']

    # Calculate required specs - LIKE-TO-LIKE (no multipliers)
    required_vcpu = on_prem_vm.cpu if on_prem_vm.cpu else 2
    required_ram = on_prem_vm.ram if on_prem_vm.ram else 8

    return {
        'required_vcpu': required_vcpu,
        'required_ram': required_ram,
        'preferred_series': preferred_series,
        'workload_type': workload,
        'generation_preference': generation_preference,
        'is_hana': is_hana
    }


def find_candidates(required_specs: Dict, azure_skus: List[AzureSKU], region: str = DEFAULT_REGION,
                    pricing_api: Optional[AzurePricingAPI] = None, check_availability: bool = True) -> List[AzureSKU]:
    """
    Filter SKUs that meet hard constraints and are available in the region

    Args:
        required_specs: Dict with required specifications
        azure_skus: List of all Azure SKUs
        region: Azure region to filter by
        pricing_api: Optional AzurePricingAPI instance for checking availability
        check_availability: If True, verify SKU availability via pricing API

    Returns:
        List of candidate SKUs that meet constraints
    """
    candidates = []
    is_hana = required_specs.get('is_hana', False)

    for sku in azure_skus:
        # Rule 5: Hard Constraints
        if sku.retired:
            continue

        # For HANA workloads: Only M-series, skip CPU check, allow 15% buffer below required RAM
        if is_hana:
            # HANA requires M-series only (includes M-series, Mv2-series, Msv2-series, etc.)
            if not sku.series.startswith('M'):
                continue

            # Allow SKUs with RAM >= 85% of required (15% buffer)
            min_ram_threshold = required_specs['required_ram'] * 0.85
            if sku.ram_gb < min_ram_threshold:
                continue
        else:
            # For non-HANA: Use standard constraints (CPU and RAM must meet or exceed)
            if sku.vcpu < required_specs['required_vcpu']:
                continue

            if sku.ram_gb < required_specs['required_ram']:
                continue

        # Check availability in region if requested
        if check_availability and pricing_api:
            if not pricing_api.check_sku_availability(sku.sku_name):
                continue

        candidates.append(sku)

    return candidates


def score_and_rank(candidates: List[AzureSKU], required_specs: Dict, on_prem_vm: OnPremVM,
                   pricing_api: Optional[AzurePricingAPI] = None) -> List[Recommendation]:
    """
    Calculate composite scores and rank candidates, including pricing

    Args:
        candidates: List of candidate SKUs
        required_specs: Dict with required specifications
        on_prem_vm: Original on-premise VM
        pricing_api: AzurePricingAPI instance for fetching prices

    Returns:
        List of Recommendation objects sorted by score (descending)
    """
    recommendations = []
    is_hana = required_specs.get('is_hana', False)

    # Determine OS type for pricing
    os_type = "Windows" if "Windows" in on_prem_vm.os else "Linux"

    for sku in candidates:
        # Rule 4: Scoring

        if is_hana:
            # HANA-specific scoring: Focus on RAM proximity
            # Calculate how close the SKU RAM is to required RAM
            ram_diff_ratio = abs(sku.ram_gb - required_specs['required_ram']) / required_specs['required_ram']

            # Perfect match (0% diff) = 100, penalize as difference grows
            # Within 15% buffer = high score (85-100)
            # Beyond 15% = lower scores
            if ram_diff_ratio <= 0.15:  # Within 15% (above or below)
                ram_score = 100 - (ram_diff_ratio * 66.67)  # Scale to maintain 85-100 range
            else:  # Beyond 15%
                ram_score = max(0, 85 - (ram_diff_ratio * 100))

            # M-SERIES ONLY: Add vCPU proximity as tiebreaker to avoid over-provisioning
            if sku.series.startswith('M'):
                # Calculate vCPU proximity score
                vcpu_diff_ratio = abs(sku.vcpu - required_specs['required_vcpu']) / required_specs['required_vcpu']

                # Penalize excessive vCPU over-provisioning
                # 0-20% over = minor penalty (score 95-100)
                # 20-50% over = moderate penalty (score 85-95)
                # 50%+ over = significant penalty (score 70-85)
                if vcpu_diff_ratio <= 0.20:
                    vcpu_score = 100 - (vcpu_diff_ratio * 25)
                elif vcpu_diff_ratio <= 0.50:
                    vcpu_score = 95 - (vcpu_diff_ratio * 20)
                else:
                    vcpu_score = max(70, 85 - (vcpu_diff_ratio * 15))

                # Combine RAM (primary, 80%) and vCPU (tiebreaker, 20%) for M-series
                size_fit_score = (ram_score * 0.80) + (vcpu_score * 0.20)
            else:
                # Non-M-series HANA: RAM only (as before)
                size_fit_score = ram_score
        else:
            # Standard scoring (penalize overhead for CPU and RAM)
            vcpu_ratio = sku.vcpu / required_specs['required_vcpu']
            ram_ratio = sku.ram_gb / required_specs['required_ram']
            overhead = vcpu_ratio * ram_ratio
            overhead_penalty = min((overhead - 1.0) * 2, 10)  # Cap at 10
            size_fit_score = max(0, 100 - (overhead_penalty * 10))

        # Series match score (treat Mv2-series, Msv2-series as part of M-series family)
        # Normalize series name for matching
        normalized_series = sku.series
        if sku.series.startswith('M') and sku.series != 'M-series':
            # Mv2-series, Msv2-series, etc. -> treat as M-series
            normalized_series = 'M-series'

        if normalized_series in required_specs['preferred_series']:
            if normalized_series == required_specs['preferred_series'][0]:
                series_match_score = 100
            else:
                series_match_score = 85
        else:
            series_match_score = 70

        # Generation score
        if sku.generation == 'v6':
            generation_score = 100
        elif sku.generation == 'v5':
            generation_score = 80
        elif sku.generation == 'v3':
            generation_score = 50
        elif sku.generation == 'v2':
            generation_score = 40
        elif sku.generation == 'v1':
            generation_score = 30
        else:
            generation_score = 60

        # Final composite score
        final_score = (size_fit_score * 0.50) + (series_match_score * 0.30) + (generation_score * 0.20)

        # Confidence level
        if final_score >= 80:
            confidence = 'HIGH'
        elif final_score >= 70:
            confidence = 'MEDIUM'
        else:
            confidence = 'LOW'

        # Generate reasoning
        reasoning_parts = []

        if is_hana:
            # HANA-specific reasoning
            reasoning_parts.append(f"SAP HANA -> {sku.series} (memory-optimized for in-memory database)")

            # Focus on RAM proximity
            ram_diff_pct = ((sku.ram_gb - required_specs['required_ram']) / required_specs['required_ram']) * 100
            if abs(ram_diff_pct) <= 1:
                reasoning_parts.append(f"Exact RAM match: {sku.ram_gb} GB")
            elif ram_diff_pct < 0:
                reasoning_parts.append(f"Closest match (within buffer): {on_prem_vm.ram:.0f}GB -> {sku.ram_gb}GB ({ram_diff_pct:+.1f}%)")
            else:
                reasoning_parts.append(f"RAM upgrade: {on_prem_vm.ram:.0f}GB -> {sku.ram_gb}GB ({ram_diff_pct:+.1f}%)")

            reasoning_parts.append(f"vCPU: {sku.vcpu} (HANA-certified)")
        elif on_prem_vm.database_type and 'Oracle' in on_prem_vm.database_type:
            reasoning_parts.append(f"Oracle DB -> {sku.series} (memory-optimized for databases)")

            # Like-to-like migration
            if sku.vcpu == on_prem_vm.cpu and sku.ram_gb == on_prem_vm.ram:
                reasoning_parts.append(f"Exact match: {sku.vcpu} vCPU, {sku.ram_gb} GB RAM")
            elif sku.vcpu >= on_prem_vm.cpu and sku.ram_gb >= on_prem_vm.ram:
                if sku.vcpu > on_prem_vm.cpu or sku.ram_gb > on_prem_vm.ram:
                    reasoning_parts.append(f"Upgraded (no exact match): {on_prem_vm.cpu:.0f}C/{on_prem_vm.ram:.0f}GB -> {sku.vcpu}C/{sku.ram_gb}GB")
                else:
                    reasoning_parts.append(f"Like-to-like: {sku.vcpu} vCPU, {sku.ram_gb} GB RAM")
        else:
            # Application server
            if sku.series == 'D-series':
                reasoning_parts.append(f"App server -> {sku.series} (cost-optimal for general workloads)")
            else:
                reasoning_parts.append(f"App server -> {sku.series} (memory headroom)")

            # Like-to-like migration
            if sku.vcpu == on_prem_vm.cpu and sku.ram_gb == on_prem_vm.ram:
                reasoning_parts.append(f"Exact match: {sku.vcpu} vCPU, {sku.ram_gb} GB RAM")
            elif sku.vcpu >= on_prem_vm.cpu and sku.ram_gb >= on_prem_vm.ram:
                if sku.vcpu > on_prem_vm.cpu or sku.ram_gb > on_prem_vm.ram:
                    reasoning_parts.append(f"Upgraded (no exact match): {on_prem_vm.cpu:.0f}C/{on_prem_vm.ram:.0f}GB -> {sku.vcpu}C/{sku.ram_gb}GB")
                else:
                    reasoning_parts.append(f"Like-to-like: {sku.vcpu} vCPU, {sku.ram_gb} GB RAM")

        reasoning_parts.append(f"{sku.series} {sku.generation} | {on_prem_vm.environment}")

        reasoning = ' | '.join(reasoning_parts)

        # Fetch pricing for all tiers if API is available
        compute_cost_payg = None
        compute_cost_ri_1y = None
        compute_cost_ri_3y = None
        licensing_cost = None
        total_cost_payg = None
        total_cost_ri_1y = None
        total_cost_ri_3y = None

        if pricing_api:
            # Get all pricing tiers from Azure API
            pricing_tiers = pricing_api.get_sku_pricing_all_tiers(sku.sku_name, os_type)
            compute_cost_payg = pricing_tiers.get('payg')
            compute_cost_ri_1y = pricing_tiers.get('ri_1y')
            compute_cost_ri_3y = pricing_tiers.get('ri_3y')

            # Calculate licensing cost using new API method (same for all tiers)
            # This handles Windows/RHEL from API and SUSE with hardcoded tiers
            licensing_cost = pricing_api.get_os_licensing_cost(on_prem_vm.os, sku.vcpu)

            # Calculate total costs for each tier
            if compute_cost_payg is not None:
                total_cost_payg = compute_cost_payg + licensing_cost
            if compute_cost_ri_1y is not None:
                total_cost_ri_1y = compute_cost_ri_1y + licensing_cost
            if compute_cost_ri_3y is not None:
                total_cost_ri_3y = compute_cost_ri_3y + licensing_cost

        # Determine if this recommendation has valid pricing
        pricing_available = (compute_cost_payg is not None or
                           compute_cost_ri_1y is not None or
                           compute_cost_ri_3y is not None)

        recommendation = Recommendation(
            sku=sku,
            score=final_score,
            confidence=confidence,
            reasoning=reasoning,
            compute_cost_payg=compute_cost_payg,
            compute_cost_ri_1y=compute_cost_ri_1y,
            compute_cost_ri_3y=compute_cost_ri_3y,
            licensing_cost=licensing_cost,
            total_cost_payg=total_cost_payg,
            total_cost_ri_1y=total_cost_ri_1y,
            total_cost_ri_3y=total_cost_ri_3y,
            pricing_available=pricing_available,
            fallback_reason=None
        )
        recommendations.append(recommendation)

    # M-SERIES COST OPTIMIZATION: Apply cost-efficiency adjustment for HANA workloads
    # This prevents selecting expensive VMs when cheaper options with similar RAM exist
    # Can be disabled by setting ENABLE_M_SERIES_COST_OPTIMIZATION = False
    if ENABLE_M_SERIES_COST_OPTIMIZATION and is_hana and recommendations:
        # Check if this is M-series workload
        is_m_series_workload = any(rec.sku.series.startswith('M') for rec in recommendations)

        if is_m_series_workload:
            # Find M-series options with pricing
            m_series_with_pricing = [rec for rec in recommendations
                                     if rec.sku.series.startswith('M') and rec.compute_cost_ri_3y is not None]

            if len(m_series_with_pricing) >= 2:  # Only adjust if we have multiple options to compare
                cheapest_cost = min(rec.compute_cost_ri_3y for rec in m_series_with_pricing)

                # Apply cost penalty to expensive M-series options
                for rec in m_series_with_pricing:
                    cost_ratio = rec.compute_cost_ri_3y / cheapest_cost

                    # Penalty for VMs that cost significantly more than the cheapest option
                    # - No penalty if cost_ratio <= 1.5 (up to 50% more expensive is acceptable)
                    # - Increasing penalty for cost_ratio > 1.5
                    # - Max penalty: 20 points (for VMs 3x+ more expensive)
                    if cost_ratio > 1.5:
                        cost_penalty = min((cost_ratio - 1.0) * 10, 20)
                        rec.score = rec.score - cost_penalty

                        # Update confidence if score dropped significantly
                        if rec.score < 80 and rec.confidence == 'HIGH':
                            rec.confidence = 'MEDIUM'
                        elif rec.score < 70 and rec.confidence == 'MEDIUM':
                            rec.confidence = 'LOW'

    # Sort by score descending
    recommendations.sort(key=lambda x: x.score, reverse=True)

    return recommendations


def generate_output(on_prem_vms: List[OnPremVM], all_recommendations: List[Dict]):
    """
    Generate console output and CSV export with pricing

    Args:
        on_prem_vms: List of on-premise VMs
        all_recommendations: List of recommendation dicts for all VMs
    """
    # Console output
    print("\n" + "=" * 120)
    print("SAP VM TO AZURE SKU MAPPING RESULTS (WITH PRICING)")
    print(f"Region: {DEFAULT_REGION.upper()} | Reserved Instance: 3 Years (Monthly Payments)")
    print("=" * 120 + "\n")

    for rec_data in all_recommendations:
        vm_name = rec_data['vm_name']
        on_prem_cpu = rec_data['on_prem_cpu']
        on_prem_ram = rec_data['on_prem_ram']
        database_type = rec_data['database_type']
        environment = rec_data['environment']
        primary = rec_data['primary']
        alternatives = rec_data['alternatives']

        print("=" * 120)
        print(f"VM: {vm_name}")

        if on_prem_cpu is not None and on_prem_ram is not None:
            db_str = f" | {database_type}" if database_type else ""
            print(f"On-Prem: {on_prem_cpu:.0f} cores, {on_prem_ram:.0f} GB RAM{db_str} | {environment}")
        else:
            print(f"On-Prem: INCOMPLETE DATA | {environment}")

        print("-" * 120)

        if primary:
            print(f"PRIMARY: {primary['sku_name']}")
            print(f"  - vCPU: {primary['vcpu']} | RAM: {primary['ram_gb']} GB | Series: {primary['series']} | Gen: {primary['generation']}")
            print(f"  - Score: {primary['score']:.0f}/100 | Confidence: {primary['confidence']}")

            # Show fallback reason if applicable
            if primary.get('fallback_reason'):
                print(f"  - NOTE: {primary['fallback_reason']}")

            # Display pricing breakdown
            if primary.get('compute_cost') is not None:
                print(f"  - Compute Cost: ${primary['compute_cost']:.2f} USD/month (3Y RI)")
                print(f"  - Licensing Cost: ${primary.get('licensing_cost', 0):.2f} USD/month ({primary.get('vcpu', 0)} vCPU)")
                print(f"  - TOTAL Cost: ${primary.get('total_cost', 0):.2f} USD/month")
                print(f"  - Pricing Source: {primary.get('pricing_source', 'N/A')}")
            else:
                print(f"  - Pricing: Not available")

            print(f"  - Reasoning: {primary['reasoning']}")

            if alternatives:
                print(f"\nAlternatives:")
                for i, alt in enumerate(alternatives, 1):
                    note_str = f" [{alt.get('note')}]" if alt.get('note') else ""
                    if alt.get('total_cost'):
                        cost_str = f", Total: ${alt['total_cost']:.2f}/mo (Compute: ${alt.get('compute_cost', 0):.2f} + License: ${alt.get('licensing_cost', 0):.2f})"
                    else:
                        cost_str = ", pricing N/A"
                    print(f"  {i}. {alt['sku_name']} (Score: {alt['score']:.0f}, {alt['vcpu']} vCPU, {alt['ram_gb']} GB{cost_str}){note_str}")
        else:
            print("PRIMARY: NO MATCH FOUND")
            print("  - Reason: Insufficient data or no SKU meets requirements")

        print()

    print("=" * 120 + "\n")

    # CSV export
    import os
    os.makedirs('output', exist_ok=True)
    csv_file = 'output/mapping_results_with_pricing_Hilton.csv'
    with open(csv_file, 'w', newline='', encoding='utf-8') as f:
        fieldnames = ['row_id', 'vm_name', 'on_prem_cpu', 'on_prem_ram', 'os', 'database_type', 'environment',
                     'region', 'is_dr', 'quantity',
                     'recommended_sku', 'vcpu', 'ram_gb',
                     'unit_compute_cost_payg', 'unit_compute_cost_ri_1y', 'unit_compute_cost_ri_3y',
                     'unit_licensing_cost_usd',
                     'unit_total_cost_payg', 'unit_total_cost_ri_1y', 'unit_total_cost_ri_3y',
                     'total_compute_cost_payg', 'total_compute_cost_ri_1y', 'total_compute_cost_ri_3y',
                     'total_licensing_cost_usd',
                     'total_cost_payg', 'total_cost_ri_1y', 'total_cost_ri_3y',
                     'pricing_available', 'fallback_reason',
                     'score', 'confidence', 'reasoning', 'alternatives']
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for rec_data in all_recommendations:
            primary = rec_data['primary']
            alternatives = rec_data['alternatives']

            # Get quantity from rec_data
            quantity = rec_data.get('quantity', 1)

            row = {
                'row_id': rec_data['row_id'],
                'vm_name': rec_data['vm_name'],
                'on_prem_cpu': rec_data['on_prem_cpu'] if rec_data['on_prem_cpu'] else 'N/A',
                'on_prem_ram': rec_data['on_prem_ram'] if rec_data['on_prem_ram'] else 'N/A',
                'os': rec_data.get('os', 'N/A'),
                'database_type': rec_data['database_type'] if rec_data['database_type'] else 'N/A',
                'environment': rec_data['environment'],
                'region': rec_data.get('region', 'N/A'),
                'is_dr': 'Yes' if rec_data.get('is_dr', False) else 'No',
                'quantity': quantity,
                'recommended_sku': primary['sku_name'] if primary else 'NO_MATCH',
                'vcpu': primary['vcpu'] if primary else 'N/A',
                'ram_gb': primary['ram_gb'] if primary else 'N/A',
                # Unit costs (per VM)
                'unit_compute_cost_payg': f"{primary['compute_cost_payg']:.2f}" if primary and primary.get('compute_cost_payg') is not None else 'N/A',
                'unit_compute_cost_ri_1y': f"{primary['compute_cost_ri_1y']:.2f}" if primary and primary.get('compute_cost_ri_1y') is not None else 'N/A',
                'unit_compute_cost_ri_3y': f"{primary['compute_cost_ri_3y']:.2f}" if primary and primary.get('compute_cost_ri_3y') is not None else 'N/A',
                'unit_licensing_cost_usd': f"{primary['licensing_cost']:.2f}" if primary and primary.get('licensing_cost') is not None else 'N/A',
                'unit_total_cost_payg': f"{primary['total_cost_payg']:.2f}" if primary and primary.get('total_cost_payg') is not None else 'N/A',
                'unit_total_cost_ri_1y': f"{primary['total_cost_ri_1y']:.2f}" if primary and primary.get('total_cost_ri_1y') is not None else 'N/A',
                'unit_total_cost_ri_3y': f"{primary['total_cost_ri_3y']:.2f}" if primary and primary.get('total_cost_ri_3y') is not None else 'N/A',
                # Total costs (unit cost × quantity)
                'total_compute_cost_payg': f"{primary['compute_cost_payg'] * quantity:.2f}" if primary and primary.get('compute_cost_payg') is not None else 'N/A',
                'total_compute_cost_ri_1y': f"{primary['compute_cost_ri_1y'] * quantity:.2f}" if primary and primary.get('compute_cost_ri_1y') is not None else 'N/A',
                'total_compute_cost_ri_3y': f"{primary['compute_cost_ri_3y'] * quantity:.2f}" if primary and primary.get('compute_cost_ri_3y') is not None else 'N/A',
                'total_licensing_cost_usd': f"{primary['licensing_cost'] * quantity:.2f}" if primary and primary.get('licensing_cost') is not None else 'N/A',
                'total_cost_payg': f"{primary['total_cost_payg'] * quantity:.2f}" if primary and primary.get('total_cost_payg') is not None else 'N/A',
                'total_cost_ri_1y': f"{primary['total_cost_ri_1y'] * quantity:.2f}" if primary and primary.get('total_cost_ri_1y') is not None else 'N/A',
                'total_cost_ri_3y': f"{primary['total_cost_ri_3y'] * quantity:.2f}" if primary and primary.get('total_cost_ri_3y') is not None else 'N/A',
                'pricing_available': 'Yes' if primary and primary.get('pricing_available') else 'No',
                'fallback_reason': primary.get('fallback_reason', '') if primary else '',
                'score': f"{primary['score']:.0f}" if primary else '0',
                'confidence': primary['confidence'] if primary else 'NONE',
                'reasoning': primary['reasoning'] if primary else (rec_data.get('manual_review_reason') or 'Insufficient data or no suitable match'),
                'alternatives': ' | '.join([f"{alt['sku_name']} ({alt['score']:.0f})" for alt in alternatives])
            }
            writer.writerow(row)

    print(f"Results exported to: {csv_file}")
    print(f"Total VMs processed: {len(all_recommendations)}")

    # Summary statistics
    complete_data = sum(1 for r in all_recommendations if r['on_prem_cpu'] is not None and r['on_prem_ram'] is not None)
    incomplete_data = len(all_recommendations) - complete_data
    matched = sum(1 for r in all_recommendations if r['primary'] is not None)
    with_pricing = sum(1 for r in all_recommendations if r['primary'] and r['primary'].get('total_cost'))

    # Calculate cost totals
    total_compute_cost = sum(r['primary']['compute_cost'] for r in all_recommendations
                            if r['primary'] and r['primary'].get('compute_cost') is not None)
    total_licensing_cost = sum(r['primary']['licensing_cost'] for r in all_recommendations
                              if r['primary'] and r['primary'].get('licensing_cost') is not None)
    total_monthly_cost = sum(r['primary']['total_cost'] for r in all_recommendations
                            if r['primary'] and r['primary'].get('total_cost'))

    print(f"\nSummary:")
    print(f"  - VMs with complete data: {complete_data}")
    print(f"  - VMs with incomplete data: {incomplete_data}")
    print(f"  - VMs with SKU match: {matched}")
    print(f"  - VMs without match: {len(all_recommendations) - matched}")
    print(f"  - VMs with pricing data: {with_pricing}")
    if with_pricing > 0:
        print(f"\nCost Summary (3Y RI):")
        print(f"  - Total compute cost: ${total_compute_cost:.2f} USD/month")
        print(f"  - Total licensing cost: ${total_licensing_cost:.2f} USD/month")
        print(f"  - TOTAL monthly cost: ${total_monthly_cost:.2f} USD/month")
        print(f"  - TOTAL annual cost: ${total_monthly_cost * 12:.2f} USD/year")


def run(input_csv, azure_skus_json, licensing_json, output_csv, region="northeurope", secondary_region=None, currency="USD", ri_term="3 Years"):
    """
    Parameterized execution function for VM mapping

    Args:
        input_csv: Path to extracted infrastructure CSV
        azure_skus_json: Path to Azure SAP-certified SKUs JSON
        licensing_json: Path to OS licensing costs JSON
        output_csv: Path to output CSV file
        region: Azure region (default: northeurope)
        secondary_region: Secondary region for DR environments (default: None)
        currency: Currency code (default: USD)
        ri_term: Reserved Instance term (default: 3 Years)

    Returns:
        tuple: (all_recommendations list, on_prem_vms list)
    """
    global DEFAULT_REGION, RESERVED_INSTANCE_TERM, CURRENCY

    # Update global config
    DEFAULT_REGION = region
    RESERVED_INSTANCE_TERM = ri_term
    CURRENCY = currency

    print("Starting SAP VM to Azure SKU Mapper with Pricing Integration...")
    print("-" * 120)

    print(f"Configuration:")
    print(f"  - Primary Region: {DEFAULT_REGION}")
    if secondary_region:
        print(f"  - Secondary Region (DR): {secondary_region}")
    print(f"  - Reserved Instance: {RESERVED_INSTANCE_TERM}")
    print(f"  - Currency: {CURRENCY}")
    print(f"\nLoading data from:\n  - {input_csv}\n  - {azure_skus_json}\n  - {licensing_json}\n")

    # Load and validate licensing costs
    licensing_data = load_os_licensing_costs(licensing_json)
    if licensing_data.get("licensing_costs"):
        print(f"Loaded OS licensing costs (last updated: {licensing_data.get('last_updated', 'N/A')})")
    else:
        print("Warning: No licensing costs loaded, using free pricing")

    on_prem_vms, azure_skus = load_data(input_csv, azure_skus_json)

    print(f"Loaded {len(on_prem_vms)} on-premise VMs")
    print(f"Loaded {len(azure_skus)} Azure certified SKUs\n")

    # Initialize pricing APIs
    print("Initializing Azure Pricing API...")
    pricing_api = AzurePricingAPI(region=DEFAULT_REGION, currency=CURRENCY)
    print(f"Primary Pricing API ready for region: {DEFAULT_REGION}")

    # Initialize secondary pricing API for DR if specified
    secondary_pricing_api = None
    if secondary_region:
        secondary_pricing_api = AzurePricingAPI(region=secondary_region, currency=CURRENCY)
        print(f"Secondary Pricing API ready for DR region: {secondary_region}")
    print()

    # Process each VM
    all_recommendations = []

    for idx, vm in enumerate(on_prem_vms, 1):
        print(f"Processing VM {idx}/{len(on_prem_vms)}: {vm.vm_name}...", end='\r')

        # Determine if this is a DR environment
        is_dr_environment = False
        vm_region = DEFAULT_REGION
        vm_pricing_api = pricing_api

        if vm.environment:
            env_lower = vm.environment.lower()
            if 'dr' in env_lower or 'disaster' in env_lower or env_lower == 'dr':
                is_dr_environment = True
                if secondary_region and secondary_pricing_api:
                    vm_region = secondary_region
                    vm_pricing_api = secondary_pricing_api
                    print(f"  [DR] Using secondary region: {secondary_region} for {vm.vm_name}")

        # Check for incomplete data (None or 0 values)
        # Skip VMs with missing or zero CPU/RAM as we cannot make valid recommendations
        if vm.cpu is None or vm.ram is None or vm.cpu == 0 or vm.ram == 0:
            rec_data = {
                'row_id': vm.row_id,
                'vm_name': vm.vm_name,
                'on_prem_cpu': vm.cpu if (vm.cpu is not None and vm.cpu != 0) else None,
                'on_prem_ram': vm.ram if (vm.ram is not None and vm.ram != 0) else None,
                'os': vm.os,
                'database_type': vm.database_type,
                'environment': vm.environment,
                'quantity': vm.quantity,
                'primary': None,
                'alternatives': [],
                'manual_review_reason': 'Insufficient data: VM has zero or missing CPU/RAM specifications'
            }
            all_recommendations.append(rec_data)
            continue

        # Classify and calculate requirements
        specs = classify_and_calculate(vm)

        # Find candidates (use appropriate region)
        candidates = find_candidates(specs, azure_skus, region=vm_region,
                                    pricing_api=None, check_availability=False)

        # Score and rank (with appropriate pricing API)
        ranked = score_and_rank(candidates, specs, vm, pricing_api=vm_pricing_api)

        # Select primary and alternatives with fallback logic
        primary = None
        alternatives = []
        fallback_applied = False
        original_top_choice = None
        manual_review_reason = None

        # Threshold for oversized fallback detection (50% larger than required)
        SIZE_MULTIPLIER_THRESHOLD = 1.5

        if ranked:
            # Try to find the best recommendation with valid pricing
            primary_rec = None
            primary_index = 0

            # First, try the top-ranked option
            # IMPORTANT: Check for RI-3Y pricing specifically since that's the selected term
            # If contract duration > 3 years, we need VMs with 3-year RI pricing available
            if ranked[0].pricing_available and ranked[0].compute_cost_ri_3y is not None:
                primary_rec = ranked[0]
            else:
                # Top choice has no pricing (or no RI-3Y pricing), find next best with RI-3Y pricing
                original_top_choice = ranked[0]

                # M-series specific logic: Prefer right-sized v2 over oversized v3
                is_m_series_hana = specs.get('is_hana', False) and original_top_choice.sku.series.startswith('M')

                if is_m_series_hana:
                    # M-SERIES ONLY: Separate candidates by generation and size
                    v3_right_sized = []
                    v2_right_sized = []

                    for i, rec in enumerate(ranked[1:], 1):
                        # Skip if no RI-3Y pricing (required for 3+ year contracts)
                        if not rec.pricing_available or rec.compute_cost_ri_3y is None:
                            continue

                        # Check if oversized (RAM only for HANA M-series)
                        is_oversized = rec.sku.ram_gb > (specs['required_ram'] * SIZE_MULTIPLIER_THRESHOLD)

                        if not is_oversized:
                            # Right-sized option - categorize by generation
                            if rec.sku.generation == 'v3':
                                v3_right_sized.append((i, rec))
                            elif rec.sku.generation == 'v2':
                                v2_right_sized.append((i, rec))

                    # Priority: v3 right-sized > v2 right-sized > manual review
                    if v3_right_sized:
                        primary_index, primary_rec = v3_right_sized[0]
                        fallback_applied = True
                        # Check if top choice has RI-3Y pricing issue
                        if original_top_choice.pricing_available and original_top_choice.compute_cost_ri_3y is None:
                            primary_rec.fallback_reason = f"Fallback: {original_top_choice.sku.sku_name} (Score: {original_top_choice.score:.0f}) lacks RI-3Y pricing in {DEFAULT_REGION}"
                        else:
                            primary_rec.fallback_reason = f"Fallback: {original_top_choice.sku.sku_name} (Score: {original_top_choice.score:.0f}) unavailable in {DEFAULT_REGION}"
                    elif v2_right_sized:
                        primary_index, primary_rec = v2_right_sized[0]
                        fallback_applied = True
                        # Check if top choice has RI-3Y pricing issue
                        if original_top_choice.pricing_available and original_top_choice.compute_cost_ri_3y is None:
                            primary_rec.fallback_reason = f"Fallback: {original_top_choice.sku.sku_name} (v3) lacks RI-3Y pricing. Using v2 generation (M-series cost-optimized)"
                        else:
                            primary_rec.fallback_reason = f"Fallback: {original_top_choice.sku.sku_name} (v3) unavailable. Using v2 generation to avoid oversizing (M-series cost-optimized)"
                    # If no right-sized options exist, primary_rec stays None -> triggers manual review

                else:
                    # STANDARD LOGIC: For all non-M-series VMs (D-series, E-series, etc.)
                    for i, rec in enumerate(ranked[1:], 1):
                        # Skip if no RI-3Y pricing (required for 3+ year contracts)
                        if rec.pricing_available and rec.compute_cost_ri_3y is not None:
                            # Check if fallback is not absurdly oversized
                            is_oversized = False

                            if specs['is_hana']:
                                # For HANA, only check RAM (vCPU not relevant)
                                if rec.sku.ram_gb > (specs['required_ram'] * SIZE_MULTIPLIER_THRESHOLD):
                                    is_oversized = True
                            else:
                                # For non-HANA, check both vCPU and RAM
                                if (rec.sku.vcpu > (specs['required_vcpu'] * SIZE_MULTIPLIER_THRESHOLD) or
                                    rec.sku.ram_gb > (specs['required_ram'] * SIZE_MULTIPLIER_THRESHOLD)):
                                    is_oversized = True

                            # If not oversized, accept this fallback
                            if not is_oversized:
                                primary_rec = rec
                                primary_index = i
                                fallback_applied = True
                                # Add fallback reason - check if top choice has RI-3Y pricing issue
                                if original_top_choice.pricing_available and original_top_choice.compute_cost_ri_3y is None:
                                    primary_rec.fallback_reason = f"Fallback: {original_top_choice.sku.sku_name} (Score: {original_top_choice.score:.0f}) lacks RI-3Y pricing in {DEFAULT_REGION}"
                                else:
                                    primary_rec.fallback_reason = f"Fallback: {original_top_choice.sku.sku_name} (Score: {original_top_choice.score:.0f}) unavailable in {DEFAULT_REGION}"
                                break
                            # If oversized, continue looking for a better option

                # If no suitable fallback found, flag for manual review
                if primary_rec is None:
                    # Check if we skipped options due to oversizing or lack of RI-3Y pricing
                    has_oversized_options = False
                    best_oversized = None

                    for i, rec in enumerate(ranked[1:], 1):
                        # Only consider options with RI-3Y pricing
                        if rec.pricing_available and rec.compute_cost_ri_3y is not None:
                            has_oversized_options = True
                            if best_oversized is None:
                                best_oversized = rec
                            break

                    if has_oversized_options and best_oversized:
                        # Create manual review message with detailed info
                        ram_increase_pct = ((best_oversized.sku.ram_gb - specs['required_ram']) / specs['required_ram']) * 100
                        vcpu_increase_pct = ((best_oversized.sku.vcpu - specs['required_vcpu']) / specs['required_vcpu']) * 100

                        manual_review_reason = (
                            f"MANUAL REVIEW REQUIRED: Top choice {original_top_choice.sku.sku_name} "
                            f"(Score: {original_top_choice.score:.0f}) unavailable in {DEFAULT_REGION}. "
                            f"Next available option {best_oversized.sku.sku_name} is oversized "
                            f"(RAM: +{ram_increase_pct:.1f}%, vCPU: +{vcpu_increase_pct:.1f}%, "
                            f"Cost: ${best_oversized.compute_cost_ri_3y:.0f}/mo RI-3Y). "
                            f"Consider: (1) Using {original_top_choice.sku.sku_name} in alternative region, "
                            f"(2) Accepting {best_oversized.sku.sku_name} if justified, "
                            f"or (3) Exploring other SKU options."
                        )

                        # Leave primary_rec as None to trigger NO_MATCH
                        fallback_applied = True
                    else:
                        # No recommendations have pricing at all, use the top choice anyway
                        primary_rec = ranked[0]

            # Build primary dict
            if primary_rec:
                primary = {
                    'sku_name': primary_rec.sku.sku_name,
                    'vcpu': primary_rec.sku.vcpu,
                    'ram_gb': primary_rec.sku.ram_gb,
                    'series': primary_rec.sku.series,
                    'generation': primary_rec.sku.generation,
                    'score': primary_rec.score,
                    'confidence': primary_rec.confidence,
                    'reasoning': primary_rec.reasoning,
                    'compute_cost_payg': primary_rec.compute_cost_payg,
                    'compute_cost_ri_1y': primary_rec.compute_cost_ri_1y,
                    'compute_cost_ri_3y': primary_rec.compute_cost_ri_3y,
                    'licensing_cost': primary_rec.licensing_cost,
                    'total_cost_payg': primary_rec.total_cost_payg,
                    'total_cost_ri_1y': primary_rec.total_cost_ri_1y,
                    'total_cost_ri_3y': primary_rec.total_cost_ri_3y,
                    'pricing_available': primary_rec.pricing_available,
                    'fallback_reason': primary_rec.fallback_reason
                }

            # Build alternatives list
            if fallback_applied and original_top_choice:
                alternatives.append({
                    'sku_name': original_top_choice.sku.sku_name,
                    'vcpu': original_top_choice.sku.vcpu,
                    'ram_gb': original_top_choice.sku.ram_gb,
                    'series': original_top_choice.sku.series,
                    'generation': original_top_choice.sku.generation,
                    'score': original_top_choice.score,
                    'confidence': original_top_choice.confidence,
                    'compute_cost_payg': original_top_choice.compute_cost_payg,
                    'compute_cost_ri_1y': original_top_choice.compute_cost_ri_1y,
                    'compute_cost_ri_3y': original_top_choice.compute_cost_ri_3y,
                    'licensing_cost': original_top_choice.licensing_cost,
                    'total_cost_payg': original_top_choice.total_cost_payg,
                    'total_cost_ri_1y': original_top_choice.total_cost_ri_1y,
                    'total_cost_ri_3y': original_top_choice.total_cost_ri_3y,
                    'pricing_available': original_top_choice.pricing_available,
                    'note': 'Top choice but unavailable in region'
                })

            # Add other alternatives
            alt_count = 0
            for i, alt_rec in enumerate(ranked):
                if i == primary_index:
                    continue
                if alt_count >= 2:
                    break
                if fallback_applied and i == 0:
                    continue

                alternatives.append({
                    'sku_name': alt_rec.sku.sku_name,
                    'vcpu': alt_rec.sku.vcpu,
                    'ram_gb': alt_rec.sku.ram_gb,
                    'series': alt_rec.sku.series,
                    'generation': alt_rec.sku.generation,
                    'score': alt_rec.score,
                    'confidence': alt_rec.confidence,
                    'compute_cost_payg': alt_rec.compute_cost_payg,
                    'compute_cost_ri_1y': alt_rec.compute_cost_ri_1y,
                    'compute_cost_ri_3y': alt_rec.compute_cost_ri_3y,
                    'licensing_cost': alt_rec.licensing_cost,
                    'total_cost_payg': alt_rec.total_cost_payg,
                    'total_cost_ri_1y': alt_rec.total_cost_ri_1y,
                    'total_cost_ri_3y': alt_rec.total_cost_ri_3y,
                    'pricing_available': alt_rec.pricing_available
                })
                alt_count += 1

        rec_data = {
            'row_id': vm.row_id,
            'vm_name': vm.vm_name,
            'on_prem_cpu': vm.cpu,
            'on_prem_ram': vm.ram,
            'os': vm.os,
            'database_type': vm.database_type,
            'environment': vm.environment,
            'region': vm_region if 'vm_region' in locals() else DEFAULT_REGION,
            'is_dr': is_dr_environment if 'is_dr_environment' in locals() else False,
            'quantity': vm.quantity,
            'primary': primary,
            'alternatives': alternatives,
            'manual_review_reason': manual_review_reason if 'manual_review_reason' in locals() else None
        }
        all_recommendations.append(rec_data)

    print(" " * 80)  # Clear progress line
    print("\nProcessing complete!\n")

    # Generate output with custom CSV path
    import os
    os.makedirs(os.path.dirname(output_csv), exist_ok=True)

    # Modify generate_output to use custom path
    _generate_output_custom(on_prem_vms, all_recommendations, output_csv)

    return all_recommendations, on_prem_vms


def _generate_output_custom(on_prem_vms, all_recommendations, csv_file):
    """Modified generate_output that accepts custom CSV path"""
    # Console output
    print("\n" + "=" * 120)
    print("SAP VM TO AZURE SKU MAPPING RESULTS (WITH PRICING)")
    print(f"Region: {DEFAULT_REGION.upper()} | Reserved Instance: 3 Years (Monthly Payments)")
    print("=" * 120 + "\n")

    for rec_data in all_recommendations:
        vm_name = rec_data['vm_name']
        on_prem_cpu = rec_data['on_prem_cpu']
        on_prem_ram = rec_data['on_prem_ram']
        database_type = rec_data['database_type']
        environment = rec_data['environment']
        primary = rec_data['primary']
        alternatives = rec_data['alternatives']

        print("=" * 120)
        print(f"VM: {vm_name}")

        if on_prem_cpu is not None and on_prem_ram is not None:
            db_str = f" | {database_type}" if database_type else ""
            print(f"On-Prem: {on_prem_cpu:.0f} cores, {on_prem_ram:.0f} GB RAM{db_str} | {environment}")
        else:
            print(f"On-Prem: INCOMPLETE DATA | {environment}")

        print("-" * 120)

        if primary:
            print(f"PRIMARY: {primary['sku_name']}")
            print(f"  - vCPU: {primary['vcpu']} | RAM: {primary['ram_gb']} GB | Series: {primary['series']} | Gen: {primary['generation']}")
            print(f"  - Score: {primary['score']:.0f}/100 | Confidence: {primary['confidence']}")

            if primary.get('fallback_reason'):
                print(f"  - NOTE: {primary['fallback_reason']}")

            if primary.get('compute_cost') is not None:
                print(f"  - Compute Cost: ${primary['compute_cost']:.2f} USD/month (3Y RI)")
                print(f"  - Licensing Cost: ${primary.get('licensing_cost', 0):.2f} USD/month ({primary.get('vcpu', 0)} vCPU)")
                print(f"  - TOTAL Cost: ${primary.get('total_cost', 0):.2f} USD/month")
                print(f"  - Pricing Source: {primary.get('pricing_source', 'N/A')}")
            else:
                print(f"  - Pricing: Not available")

            print(f"  - Reasoning: {primary['reasoning']}")

            if alternatives:
                print(f"\nAlternatives:")
                for i, alt in enumerate(alternatives, 1):
                    note_str = f" [{alt.get('note')}]" if alt.get('note') else ""
                    if alt.get('total_cost'):
                        cost_str = f", Total: ${alt['total_cost']:.2f}/mo (Compute: ${alt.get('compute_cost', 0):.2f} + License: ${alt.get('licensing_cost', 0):.2f})"
                    else:
                        cost_str = ", pricing N/A"
                    print(f"  {i}. {alt['sku_name']} (Score: {alt['score']:.0f}, {alt['vcpu']} vCPU, {alt['ram_gb']} GB{cost_str}){note_str}")
        else:
            print("PRIMARY: NO MATCH FOUND")
            print("  - Reason: Insufficient data or no SKU meets requirements")

        print()

    print("=" * 120 + "\n")

    # CSV export
    with open(csv_file, 'w', newline='', encoding='utf-8') as f:
        fieldnames = ['row_id', 'vm_name', 'on_prem_cpu', 'on_prem_ram', 'os', 'database_type', 'environment',
                     'region', 'is_dr', 'quantity',
                     'recommended_sku', 'vcpu', 'ram_gb',
                     'unit_compute_cost_payg', 'unit_compute_cost_ri_1y', 'unit_compute_cost_ri_3y',
                     'unit_licensing_cost_usd',
                     'unit_total_cost_payg', 'unit_total_cost_ri_1y', 'unit_total_cost_ri_3y',
                     'total_compute_cost_payg', 'total_compute_cost_ri_1y', 'total_compute_cost_ri_3y',
                     'total_licensing_cost_usd',
                     'total_cost_payg', 'total_cost_ri_1y', 'total_cost_ri_3y',
                     'pricing_available', 'fallback_reason',
                     'score', 'confidence', 'reasoning', 'alternatives']
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for rec_data in all_recommendations:
            primary = rec_data['primary']
            alternatives = rec_data['alternatives']

            # Get quantity from rec_data
            quantity = rec_data.get('quantity', 1)

            row = {
                'row_id': rec_data['row_id'],
                'vm_name': rec_data['vm_name'],
                'on_prem_cpu': rec_data['on_prem_cpu'] if rec_data['on_prem_cpu'] else 'N/A',
                'on_prem_ram': rec_data['on_prem_ram'] if rec_data['on_prem_ram'] else 'N/A',
                'os': rec_data.get('os', 'N/A'),
                'database_type': rec_data['database_type'] if rec_data['database_type'] else 'N/A',
                'environment': rec_data['environment'],
                'region': rec_data.get('region', 'N/A'),
                'is_dr': 'Yes' if rec_data.get('is_dr', False) else 'No',
                'quantity': quantity,
                'recommended_sku': primary['sku_name'] if primary else 'NO_MATCH',
                'vcpu': primary['vcpu'] if primary else 'N/A',
                'ram_gb': primary['ram_gb'] if primary else 'N/A',
                # Unit costs (per VM)
                'unit_compute_cost_payg': f"{primary['compute_cost_payg']:.2f}" if primary and primary.get('compute_cost_payg') is not None else 'N/A',
                'unit_compute_cost_ri_1y': f"{primary['compute_cost_ri_1y']:.2f}" if primary and primary.get('compute_cost_ri_1y') is not None else 'N/A',
                'unit_compute_cost_ri_3y': f"{primary['compute_cost_ri_3y']:.2f}" if primary and primary.get('compute_cost_ri_3y') is not None else 'N/A',
                'unit_licensing_cost_usd': f"{primary['licensing_cost']:.2f}" if primary and primary.get('licensing_cost') is not None else 'N/A',
                'unit_total_cost_payg': f"{primary['total_cost_payg']:.2f}" if primary and primary.get('total_cost_payg') is not None else 'N/A',
                'unit_total_cost_ri_1y': f"{primary['total_cost_ri_1y']:.2f}" if primary and primary.get('total_cost_ri_1y') is not None else 'N/A',
                'unit_total_cost_ri_3y': f"{primary['total_cost_ri_3y']:.2f}" if primary and primary.get('total_cost_ri_3y') is not None else 'N/A',
                # Total costs (unit cost × quantity)
                'total_compute_cost_payg': f"{primary['compute_cost_payg'] * quantity:.2f}" if primary and primary.get('compute_cost_payg') is not None else 'N/A',
                'total_compute_cost_ri_1y': f"{primary['compute_cost_ri_1y'] * quantity:.2f}" if primary and primary.get('compute_cost_ri_1y') is not None else 'N/A',
                'total_compute_cost_ri_3y': f"{primary['compute_cost_ri_3y'] * quantity:.2f}" if primary and primary.get('compute_cost_ri_3y') is not None else 'N/A',
                'total_licensing_cost_usd': f"{primary['licensing_cost'] * quantity:.2f}" if primary and primary.get('licensing_cost') is not None else 'N/A',
                'total_cost_payg': f"{primary['total_cost_payg'] * quantity:.2f}" if primary and primary.get('total_cost_payg') is not None else 'N/A',
                'total_cost_ri_1y': f"{primary['total_cost_ri_1y'] * quantity:.2f}" if primary and primary.get('total_cost_ri_1y') is not None else 'N/A',
                'total_cost_ri_3y': f"{primary['total_cost_ri_3y'] * quantity:.2f}" if primary and primary.get('total_cost_ri_3y') is not None else 'N/A',
                'pricing_available': 'Yes' if primary and primary.get('pricing_available') else 'No',
                'fallback_reason': primary.get('fallback_reason', '') if primary else '',
                'score': f"{primary['score']:.0f}" if primary else '0',
                'confidence': primary['confidence'] if primary else 'NONE',
                'reasoning': primary['reasoning'] if primary else (rec_data.get('manual_review_reason') or 'Insufficient data or no suitable match'),
                'alternatives': ' | '.join([f"{alt['sku_name']} ({alt['score']:.0f})" for alt in alternatives])
            }
            writer.writerow(row)

    print(f"Results exported to: {csv_file}")
    print(f"Total VMs processed: {len(all_recommendations)}")

    # Summary statistics
    complete_data = sum(1 for r in all_recommendations if r['on_prem_cpu'] is not None and r['on_prem_ram'] is not None)
    incomplete_data = len(all_recommendations) - complete_data
    matched = sum(1 for r in all_recommendations if r['primary'] is not None)
    with_pricing = sum(1 for r in all_recommendations if r['primary'] and r['primary'].get('total_cost'))

    # Calculate cost totals
    total_compute_cost = sum(r['primary']['compute_cost'] for r in all_recommendations
                            if r['primary'] and r['primary'].get('compute_cost') is not None)
    total_licensing_cost = sum(r['primary']['licensing_cost'] for r in all_recommendations
                              if r['primary'] and r['primary'].get('licensing_cost') is not None)
    total_monthly_cost = sum(r['primary']['total_cost'] for r in all_recommendations
                            if r['primary'] and r['primary'].get('total_cost'))

    print(f"\nSummary:")
    print(f"  - VMs with complete data: {complete_data}")
    print(f"  - VMs with incomplete data: {incomplete_data}")
    print(f"  - VMs with SKU match: {matched}")
    print(f"  - VMs without match: {len(all_recommendations) - matched}")
    print(f"  - VMs with pricing data: {with_pricing}")
    if with_pricing > 0:
        print(f"\nCost Summary (3Y RI):")
        print(f"  - Total compute cost: ${total_compute_cost:.2f} USD/month")
        print(f"  - Total licensing cost: ${total_licensing_cost:.2f} USD/month")
        print(f"  - TOTAL monthly cost: ${total_monthly_cost:.2f} USD/month")
        print(f"  - TOTAL annual cost: ${total_monthly_cost * 12:.2f} USD/year")


def main():
    """Main execution function"""
    print("Starting SAP VM to Azure SKU Mapper with Pricing Integration...")
    print("-" * 120)

    # Load data
    on_prem_csv = "data/extracted_infrastructure_Hilton.csv"
    azure_json = "data/sap_certified_vms.json"
    licensing_json = "data/os_licensing_costs.json"

    print(f"Configuration:")
    print(f"  - Region: {DEFAULT_REGION}")
    print(f"  - Reserved Instance: {RESERVED_INSTANCE_TERM}")
    print(f"  - Currency: {CURRENCY}")
    print(f"\nLoading data from:\n  - {on_prem_csv}\n  - {azure_json}\n  - {licensing_json}\n")

    # Load and validate licensing costs
    licensing_data = load_os_licensing_costs(licensing_json)
    if licensing_data.get("licensing_costs"):
        print(f"Loaded OS licensing costs (last updated: {licensing_data.get('last_updated', 'N/A')})")
    else:
        print("Warning: No licensing costs loaded, using free pricing")

    on_prem_vms, azure_skus = load_data(on_prem_csv, azure_json)

    print(f"Loaded {len(on_prem_vms)} on-premise VMs")
    print(f"Loaded {len(azure_skus)} Azure certified SKUs\n")

    # Initialize pricing API
    print("Initializing Azure Pricing API...")
    pricing_api = AzurePricingAPI(region=DEFAULT_REGION, currency=CURRENCY)
    print("Pricing API ready\n")

    # Process each VM
    all_recommendations = []

    for idx, vm in enumerate(on_prem_vms, 1):
        print(f"Processing VM {idx}/{len(on_prem_vms)}: {vm.vm_name}...", end='\r')

        # Check for incomplete data (None or 0 values)
        # Skip VMs with missing or zero CPU/RAM as we cannot make valid recommendations
        if vm.cpu is None or vm.ram is None or vm.cpu == 0 or vm.ram == 0:
            rec_data = {
                'row_id': vm.row_id,
                'vm_name': vm.vm_name,
                'on_prem_cpu': vm.cpu if (vm.cpu is not None and vm.cpu != 0) else None,
                'on_prem_ram': vm.ram if (vm.ram is not None and vm.ram != 0) else None,
                'os': vm.os,
                'database_type': vm.database_type,
                'environment': vm.environment,
                'quantity': vm.quantity,
                'primary': None,
                'alternatives': [],
                'manual_review_reason': 'Insufficient data: VM has zero or missing CPU/RAM specifications'
            }
            all_recommendations.append(rec_data)
            continue

        # Classify and calculate requirements
        specs = classify_and_calculate(vm)

        # Find candidates (without upfront availability check for performance)
        # Availability will be checked via pricing API during scoring
        candidates = find_candidates(specs, azure_skus, region=DEFAULT_REGION,
                                    pricing_api=None, check_availability=False)

        # Score and rank (with pricing)
        ranked = score_and_rank(candidates, specs, vm, pricing_api=pricing_api)

        # Select primary and alternatives with fallback logic
        primary = None
        alternatives = []
        fallback_applied = False
        original_top_choice = None

        if ranked:
            # Try to find the best recommendation with valid pricing
            primary_rec = None
            primary_index = 0

            # First, try the top-ranked option
            if ranked[0].pricing_available:
                primary_rec = ranked[0]
            else:
                # Top choice has no pricing, find next best with pricing
                original_top_choice = ranked[0]
                for i, rec in enumerate(ranked[1:], 1):
                    if rec.pricing_available:
                        primary_rec = rec
                        primary_index = i
                        fallback_applied = True
                        # Add fallback reason
                        primary_rec.fallback_reason = f"Fallback: {original_top_choice.sku.sku_name} (Score: {original_top_choice.score:.0f}) unavailable in {DEFAULT_REGION}"
                        break

                # If no recommendations have pricing, use the top choice anyway
                if primary_rec is None:
                    primary_rec = ranked[0]

            # Build primary dict
            if primary_rec:
                primary = {
                    'sku_name': primary_rec.sku.sku_name,
                    'vcpu': primary_rec.sku.vcpu,
                    'ram_gb': primary_rec.sku.ram_gb,
                    'series': primary_rec.sku.series,
                    'generation': primary_rec.sku.generation,
                    'score': primary_rec.score,
                    'confidence': primary_rec.confidence,
                    'reasoning': primary_rec.reasoning,
                    'compute_cost_payg': primary_rec.compute_cost_payg,
                    'compute_cost_ri_1y': primary_rec.compute_cost_ri_1y,
                    'compute_cost_ri_3y': primary_rec.compute_cost_ri_3y,
                    'licensing_cost': primary_rec.licensing_cost,
                    'total_cost_payg': primary_rec.total_cost_payg,
                    'total_cost_ri_1y': primary_rec.total_cost_ri_1y,
                    'total_cost_ri_3y': primary_rec.total_cost_ri_3y,
                    'pricing_available': primary_rec.pricing_available,
                    'fallback_reason': primary_rec.fallback_reason
                }

            # Build alternatives list
            # If fallback was applied, include original top choice in alternatives
            if fallback_applied and original_top_choice:
                alternatives.append({
                    'sku_name': original_top_choice.sku.sku_name,
                    'vcpu': original_top_choice.sku.vcpu,
                    'ram_gb': original_top_choice.sku.ram_gb,
                    'series': original_top_choice.sku.series,
                    'generation': original_top_choice.sku.generation,
                    'score': original_top_choice.score,
                    'confidence': original_top_choice.confidence,
                    'compute_cost_payg': original_top_choice.compute_cost_payg,
                    'compute_cost_ri_1y': original_top_choice.compute_cost_ri_1y,
                    'compute_cost_ri_3y': original_top_choice.compute_cost_ri_3y,
                    'licensing_cost': original_top_choice.licensing_cost,
                    'total_cost_payg': original_top_choice.total_cost_payg,
                    'total_cost_ri_1y': original_top_choice.total_cost_ri_1y,
                    'total_cost_ri_3y': original_top_choice.total_cost_ri_3y,
                    'pricing_available': original_top_choice.pricing_available,
                    'note': 'Top choice but unavailable in region'
                })

            # Add other alternatives (skip the one we selected as primary)
            alt_count = 0
            for i, alt_rec in enumerate(ranked):
                if i == primary_index:  # Skip the one we selected as primary
                    continue
                if alt_count >= 2:  # Limit to 2 alternatives
                    break
                if fallback_applied and i == 0:  # Skip if already added as original top choice
                    continue

                alternatives.append({
                    'sku_name': alt_rec.sku.sku_name,
                    'vcpu': alt_rec.sku.vcpu,
                    'ram_gb': alt_rec.sku.ram_gb,
                    'series': alt_rec.sku.series,
                    'generation': alt_rec.sku.generation,
                    'score': alt_rec.score,
                    'confidence': alt_rec.confidence,
                    'compute_cost_payg': alt_rec.compute_cost_payg,
                    'compute_cost_ri_1y': alt_rec.compute_cost_ri_1y,
                    'compute_cost_ri_3y': alt_rec.compute_cost_ri_3y,
                    'licensing_cost': alt_rec.licensing_cost,
                    'total_cost_payg': alt_rec.total_cost_payg,
                    'total_cost_ri_1y': alt_rec.total_cost_ri_1y,
                    'total_cost_ri_3y': alt_rec.total_cost_ri_3y,
                    'pricing_available': alt_rec.pricing_available
                })
                alt_count += 1

        rec_data = {
            'row_id': vm.row_id,
            'vm_name': vm.vm_name,
            'on_prem_cpu': vm.cpu,
            'on_prem_ram': vm.ram,
            'os': vm.os,
            'database_type': vm.database_type,
            'environment': vm.environment,
            'region': vm_region if 'vm_region' in locals() else DEFAULT_REGION,
            'is_dr': is_dr_environment if 'is_dr_environment' in locals() else False,
            'quantity': vm.quantity,
            'primary': primary,
            'alternatives': alternatives,
            'manual_review_reason': manual_review_reason if 'manual_review_reason' in locals() else None
        }
        all_recommendations.append(rec_data)

    print(" " * 80)  # Clear progress line
    print("\nProcessing complete!\n")

    # Generate output
    generate_output(on_prem_vms, all_recommendations)


if __name__ == "__main__":
    main()
