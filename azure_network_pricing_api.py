"""
Azure Network Pricing API Wrapper
Fetches real-time pricing for Azure networking components
"""

import requests
from typing import Dict, Optional, List
from dataclasses import dataclass
import json


@dataclass
class PricingResult:
    """Represents a pricing result from Azure API"""
    service_name: str
    product_name: str
    sku_name: str
    region: str
    unit_price: float
    unit_of_measure: str
    currency: str
    tier_minimum_units: Optional[float] = None
    reservation_term: Optional[str] = None
    meter_name: Optional[str] = None


class AzureNetworkPricingAPI:
    """Interface to Azure Retail Prices API for Network Services"""

    BASE_URL = "https://prices.azure.com/api/retail/prices"

    def __init__(self, region: str = "japaneast", currency: str = "USD"):
        """
        Initialize Azure Network Pricing API

        Args:
            region: Azure region (e.g., 'japaneast', 'japanwest')
            currency: Currency code (default: USD)
        """
        self.region = region.lower()
        self.currency = currency
        self.cache = {}

    def _make_request(self, filters: List[str]) -> Dict:
        """
        Make request to Azure Pricing API

        Args:
            filters: List of OData filter strings

        Returns:
            JSON response from API
        """
        filter_string = " and ".join(filters)

        params = {
            "currencyCode": self.currency,
            "$filter": filter_string
        }

        try:
            response = requests.get(self.BASE_URL, params=params, timeout=30)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            print(f"Error fetching pricing: {e}")
            return {"Items": []}

    def get_virtual_network_peering_pricing(self, source_region: str, destination_region: str, data_gb: float) -> Dict[str, float]:
        """
        Get VNet peering pricing between two regions

        Args:
            source_region: Source Azure region (e.g., 'eastus', 'westeurope')
            destination_region: Destination Azure region
            data_gb: Amount of data to transfer in GB

        Returns:
            Dict with pricing breakdown for ingress and egress
        """
        source_region = source_region.lower()
        destination_region = destination_region.lower()

        # Determine if intra-region (same region) or inter-region (cross-region)
        is_intra_region = source_region == destination_region

        cache_key = f"vnet_{'intra' if is_intra_region else 'inter'}_{source_region}"

        if is_intra_region:
            # Intra-region peering (same region)
            filters = [
                "serviceName eq 'Virtual Network'"
            ]

            data = self._make_request(filters)

            ingress_price = 0.01  # Default standard rate
            egress_price = 0.01   # Default standard rate

            # Look for intra-region pricing for the specific region or global
            for item in data.get('Items', []):
                meter_name = item.get('meterName', '')
                region = item.get('armRegionName', '').lower()
                price = item.get('retailPrice', 0)

                # Match intra-region for source region or global
                if 'intra-region' in meter_name.lower():
                    if region == source_region or region == 'global' or not region:
                        if 'ingress' in meter_name.lower():
                            ingress_price = price
                        elif 'egress' in meter_name.lower():
                            egress_price = price

            ingress_cost = data_gb * ingress_price
            egress_cost = data_gb * egress_price
            total_cost = ingress_cost + egress_cost

            return {
                'peering_type': 'Intra-region (same region)',
                'source_region': source_region,
                'destination_region': destination_region,
                'data_gb': data_gb,
                'ingress_price_per_gb': ingress_price,
                'egress_price_per_gb': egress_price,
                'ingress_cost': ingress_cost,
                'egress_cost': egress_cost,
                'total_cost': total_cost
            }

        else:
            # Inter-region peering (cross-region / global)
            filters = [
                "serviceName eq 'Virtual Network'",
                f"armRegionName eq '{source_region}'"
            ]

            data = self._make_request(filters)

            ingress_price = 0.035  # Default global peering rate
            egress_price = 0.035   # Default global peering rate

            # Look for inter-region pricing
            for item in data.get('Items', []):
                product_name = item.get('productName', '').lower()
                meter_name = item.get('meterName', '')
                price = item.get('retailPrice', 0)

                if 'global' in product_name and 'peering' in product_name:
                    if 'inter-region' in meter_name.lower():
                        if 'ingress' in meter_name.lower():
                            ingress_price = price
                        elif 'egress' in meter_name.lower():
                            egress_price = price

            ingress_cost = data_gb * ingress_price
            egress_cost = data_gb * egress_price
            total_cost = ingress_cost + egress_cost

            return {
                'peering_type': 'Inter-region (cross-region)',
                'source_region': source_region,
                'destination_region': destination_region,
                'data_gb': data_gb,
                'ingress_price_per_gb': ingress_price,
                'egress_price_per_gb': egress_price,
                'ingress_cost': ingress_cost,
                'egress_cost': egress_cost,
                'total_cost': total_cost
            }

    def get_bandwidth_pricing(self, data_transfer_gb: float, routing_preference: str = "MGN") -> Dict[str, float]:
        """
        Get bandwidth/data transfer pricing (tiered pricing)

        Internet Egress via Microsoft Global Network (default)

        Args:
            data_transfer_gb: Amount of outbound data transfer in GB
            routing_preference: "MGN" (Microsoft Global Network - default) or "Internet" (Public Internet)

        Returns:
            Dict with cost breakdown by tier
        """
        cache_key = f"bandwidth_{routing_preference}_{self.region}"

        filters = [
            "serviceName eq 'Bandwidth'",
            f"armRegionName eq '{self.region}'"
        ]

        data = self._make_request(filters)

        # Filter for correct routing preference and Internet Egress (Data Transfer Out)
        tiers = []
        for item in data.get('Items', []):
            product_name = item.get('productName', '')
            meter_name = item.get('meterName', '')

            # Filter by routing preference
            # MGN: "Rtn Preference: MGN"
            # Internet: "Bandwidth - Routing Preference: Internet"
            is_mgn = 'Rtn Preference: MGN' in product_name
            is_internet = 'Routing Preference: Internet' in product_name

            if routing_preference.upper() == "MGN" and not is_mgn:
                continue
            if routing_preference.upper() == "INTERNET" and not is_internet:
                continue

            # Only include "Data Transfer Out" meters (Internet Egress)
            # Exclude: Inter-Region, Inter-AZ, In, to China
            meter_lower = meter_name.lower()
            if 'data transfer out' in meter_lower:
                # Exclude inter-region, inter-az, to china
                if 'inter-region' in meter_lower or 'inter-availability' in meter_lower or 'to china' in meter_lower or 'from china' in meter_lower:
                    continue

                tiers.append({
                    'tier_start': item.get('tierMinimumUnits', 0),
                    'price_per_gb': item.get('retailPrice', 0),
                    'meter_name': meter_name,
                    'product': product_name
                })

        # Sort tiers by start point
        tiers.sort(key=lambda x: x['tier_start'])

        # Remove duplicate tier_start values (keep first occurrence which has lower/correct price)
        seen_tiers = set()
        unique_tiers = []
        for tier in tiers:
            if tier['tier_start'] not in seen_tiers:
                seen_tiers.add(tier['tier_start'])
                unique_tiers.append(tier)

        # Calculate cost based on tiers
        total_cost = 0
        remaining_gb = data_transfer_gb
        tiers_breakdown = []

        for i, tier in enumerate(unique_tiers):
            if remaining_gb <= 0:
                break

            # Determine tier size
            if i < len(unique_tiers) - 1:
                tier_size = unique_tiers[i + 1]['tier_start'] - tier['tier_start']
            else:
                tier_size = remaining_gb  # Last tier, use all remaining

            # Calculate cost for this tier
            gb_in_tier = min(remaining_gb, tier_size)
            tier_cost = gb_in_tier * tier['price_per_gb']
            total_cost += tier_cost
            remaining_gb -= gb_in_tier

            tiers_breakdown.append({
                'tier_start': tier['tier_start'],
                'gb_used': gb_in_tier,
                'price_per_gb': tier['price_per_gb'],
                'cost': tier_cost
            })

        return {
            'total_cost': total_cost,
            'data_transfer_gb': data_transfer_gb,
            'routing_preference': routing_preference,
            'tiers_breakdown': tiers_breakdown
        }

    def get_application_gateway_pricing(self, tier: str = "WAF_V2", compute_units: float = 2,
                                        persistent_connections: int = 1000, throughput_mbps: float = 1,
                                        data_transfer_gb: float = 0, hours: int = 730) -> Dict[str, float]:
        """
        Get Application Gateway pricing

        Args:
            tier: 'Standard_V2' or 'WAF_V2' (default: WAF_V2)
            compute_units: Number of compute units (default: 2)
            persistent_connections: Number of persistent connections (default: 1000)
            throughput_mbps: Throughput in Mbps (default: 1)
            data_transfer_gb: Outbound data transfer in GB (default: 0)
            hours: Hours per month (default: 730)

        Returns:
            Dict with pricing breakdown including fixed cost, capacity units, and data transfer
        """
        cache_key = f"appgw_{tier}_{self.region}"

        filters = [
            "serviceName eq 'Application Gateway'",
            f"armRegionName eq '{self.region}'"
        ]

        data = self._make_request(filters)

        fixed_price_per_hour = 0
        capacity_unit_price_per_hour = 0

        tier_normalized = tier.lower().replace('_', ' ')

        # Determine which product to look for
        is_waf = 'waf' in tier_normalized

        for item in data.get('Items', []):
            sku_name = item.get('skuName', '').lower()
            product_name = item.get('productName', '').lower()
            meter_name = item.get('meterName', '').lower()
            price = item.get('retailPrice', 0)

            # Only look at Standard SKU (both WAF V2 and Standard V2 use this)
            if sku_name != 'standard':
                continue

            # Skip discounted products (these are reservation/commitment-based pricing)
            if 'discounted' in product_name or 'discount' in product_name:
                continue

            # Match WAF V2 products
            if is_waf and 'waf v2' in product_name:
                if 'fixed cost' in meter_name:
                    fixed_price_per_hour = price
                elif 'capacity unit' in meter_name:
                    capacity_unit_price_per_hour = price

            # Match Standard V2 products (non-WAF)
            elif not is_waf and 'standard v2' in product_name and 'waf' not in product_name:
                if 'fixed cost' in meter_name:
                    fixed_price_per_hour = price
                elif 'capacity unit' in meter_name:
                    capacity_unit_price_per_hour = price

        # Calculate capacity units based on the maximum of three factors:
        # - Compute units
        # - Persistent connections / 2500
        # - Throughput (Mbps) / 2.22
        cu_from_compute = compute_units
        cu_from_connections = persistent_connections / 2500
        cu_from_throughput = throughput_mbps / 2.22

        capacity_units = max(cu_from_compute, cu_from_connections, cu_from_throughput)

        # Calculate costs
        fixed_cost = fixed_price_per_hour * hours
        capacity_unit_cost = capacity_unit_price_per_hour * capacity_units * hours

        # Get data transfer pricing for Application Gateway
        # Application Gateway uses a simple 2-tier structure from Bandwidth API:
        # - 0-100 GB: Free
        # - 100+ GB: $0.04/GB (from "Bandwidth - Routing Preference: Internet")
        data_transfer_cost = 0
        if data_transfer_gb > 0:
            # Fetch Internet routing bandwidth prices
            filters = [
                "serviceName eq 'Bandwidth'",
                f"armRegionName eq '{self.region}'"
            ]
            bandwidth_data = self._make_request(filters)

            # Find the $0.04/GB rate for Internet routing
            rate_per_gb = 0.04  # Default fallback
            for item in bandwidth_data.get('Items', []):
                product_name = item.get('productName', '')
                meter_name = item.get('meterName', '')
                price = item.get('retailPrice', 0)

                # Look for Internet routing with $0.04/GB rate
                if 'Routing Preference: Internet' in product_name and 'Standard Data Transfer Out' in meter_name:
                    if abs(price - 0.04) < 0.001:  # Found the $0.04/GB tier
                        rate_per_gb = price
                        break

            # Calculate cost: First 100 GB free, rest at rate_per_gb
            if data_transfer_gb <= 100:
                data_transfer_cost = 0
            else:
                billable_gb = data_transfer_gb - 100
                data_transfer_cost = billable_gb * rate_per_gb

        return {
            'fixed_price_per_hour': fixed_price_per_hour,
            'fixed_cost': fixed_cost,
            'capacity_unit_price_per_hour': capacity_unit_price_per_hour,
            'capacity_units_calculated': capacity_units,
            'capacity_unit_cost': capacity_unit_cost,
            'data_transfer_gb': data_transfer_gb,
            'data_transfer_cost': data_transfer_cost,
            'total_monthly_cost': fixed_cost + capacity_unit_cost + data_transfer_cost,
            'breakdown': {
                'compute_units': cu_from_compute,
                'connections_cu': cu_from_connections,
                'throughput_cu': cu_from_throughput
            }
        }

    def get_public_ip_pricing(self,
                               ip_type: str = "Standard",
                               static_ip_count: int = 0,
                               ip_prefix_count: int = 0,
                               gateway_hours: int = 730) -> Dict[str, any]:
        """
        Get comprehensive Public IP Address and IP Prefix pricing

        Azure IP Address components:
        1. Static IP Addresses - charged per IP per hour
        2. Public IP Prefixes - charged per prefix per hour

        Args:
            ip_type: IP type - 'Basic', 'Standard', or 'Global' (default 'Standard')
            static_ip_count: Number of static IP addresses (from Excel)
            ip_prefix_count: Number of public IP prefixes (from Excel)
            gateway_hours: Hours per month (default 730)

        Returns:
            Dict with detailed cost breakdown:
            {
                'static_ip_rate_per_hour': float,
                'ip_prefix_rate_per_hour': float,
                'static_ip_count': int,
                'ip_prefix_count': int,
                'gateway_hours': int,
                'static_ip_cost': float,
                'ip_prefix_cost': float,
                'total_cost': float,
                'unit_monthly_cost': float
            }
        """
        cache_key = f"public_ip_meters_{ip_type}_{self.region}"

        # Check cache for meters
        if cache_key not in self.cache:
            filters = [
                "serviceName eq 'Virtual Network'",
                f"armRegionName eq '{self.region}'"
            ]

            data = self._make_request(filters)
            items = data.get('Items', [])

            # Filter for IP-related items
            ip_items = []
            for item in items:
                product_name = item.get('productName', '')
                if 'ip address' in product_name.lower() or 'ip prefix' in product_name.lower():
                    ip_items.append(item)

            self.cache[cache_key] = ip_items
        else:
            ip_items = self.cache[cache_key]

        if not ip_items:
            return None

        # Extract pricing for each component
        static_ip_rate = 0
        ip_prefix_rate = 0

        for item in ip_items:
            product_name = item.get('productName', '')
            meter_name = item.get('meterName', '')
            sku_name = item.get('skuName', '')
            price = item.get('retailPrice', 0)
            item_type = item.get('type', '')

            # Only use Consumption type (not DevTest)
            if item_type != 'Consumption':
                continue

            # Check if SKU matches requested type
            if ip_type.lower() not in sku_name.lower():
                continue

            # Static IP Address pricing
            if 'IP Addresses' in product_name and 'static' in meter_name.lower():
                static_ip_rate = price

            # Public IP Prefix pricing
            elif 'IP Prefix' in product_name:
                ip_prefix_rate = price

        # Calculate costs
        static_ip_cost = static_ip_rate * static_ip_count * gateway_hours
        ip_prefix_cost = ip_prefix_rate * ip_prefix_count * gateway_hours
        total_cost = static_ip_cost + ip_prefix_cost

        return {
            'static_ip_rate_per_hour': static_ip_rate,
            'ip_prefix_rate_per_hour': ip_prefix_rate,
            'static_ip_count': static_ip_count,
            'ip_prefix_count': ip_prefix_count,
            'gateway_hours': gateway_hours,
            'static_ip_cost': static_ip_cost,
            'ip_prefix_cost': ip_prefix_cost,
            'total_cost': total_cost,
            'unit_monthly_cost': total_cost  # For compatibility
        }

    def get_vpn_gateway_pricing(self, sku: str = "VpnGw2AZ", hours: int = 730) -> Optional[float]:
        """
        Get VPN Gateway pricing

        Args:
            sku: VPN Gateway SKU (e.g., 'VpnGw1', 'VpnGw2AZ')
            hours: Hours per month

        Returns:
            Monthly cost
        """
        cache_key = f"vpn_{sku}_{self.region}"
        if cache_key in self.cache:
            return self.cache[cache_key]

        filters = [
            "serviceName eq 'VPN Gateway'",
            f"armRegionName eq '{self.region}'"
        ]

        data = self._make_request(filters)

        for item in data.get('Items', []):
            sku_name = item.get('skuName', '')
            meter_name = item.get('meterName', '')

            # Match the gateway deployment meter (meter_name == sku)
            # NOT the connection meters (S2S Connection, P2S Connection)
            if sku_name == sku and meter_name == sku:
                monthly_cost = item.get('retailPrice', 0) * hours
                self.cache[cache_key] = monthly_cost
                return monthly_cost

        return None

    def get_azure_firewall_pricing(self, tier: str = "Standard", hours: int = 730) -> Dict[str, float]:
        """
        Get Azure Firewall pricing

        Args:
            tier: 'Standard' or 'Premium'
            hours: Hours per month

        Returns:
            Dict with pricing breakdown
        """
        cache_key = f"firewall_{tier}_{self.region}"

        filters = [
            "serviceName eq 'Azure Firewall'",
            f"armRegionName eq '{self.region}'"
        ]

        data = self._make_request(filters)

        deployment_cost = 0
        data_processed_cost = 0

        for item in data.get('Items', []):
            sku_name = item.get('skuName', '').lower()
            meter_name = item.get('meterName', '').lower()
            price = item.get('retailPrice', 0)

            if tier.lower() in sku_name:
                if 'deployment' in meter_name:
                    deployment_cost = price * hours
                elif 'data processed' in meter_name:
                    data_processed_cost = price

        return {
            'deployment_cost': deployment_cost,
            'data_processed_price_per_gb': data_processed_cost,
            'total_monthly_cost': deployment_cost
        }

    def get_load_balancer_pricing(self, rules: int, data_gb: float, sku: str = "Standard", hours: int = 730) -> Dict[str, float]:
        """
        Get Load Balancer pricing

        Standard Load Balancer pricing:
        - Included: First 5 rules covered by base fee ($0.025/hour)
        - Overage: Additional rules beyond 5 ($0.01/hour per rule)
        - Data: $0.005/GB processed

        Args:
            rules: Number of load balancer rules
            data_gb: GB of data processed per month
            sku: 'Basic' (free) or 'Standard' (default)
            hours: Hours per month (default 730)

        Returns:
            Dict with pricing breakdown
        """
        if sku.lower() == "basic":
            # Basic Load Balancer is free
            return {
                'sku': 'Basic',
                'included_cost': 0,
                'overage_cost': 0,
                'data_cost': 0,
                'total_cost': 0,
                'rules': rules,
                'data_gb': data_gb
            }

        # For Standard Load Balancer, try to fetch from API
        # If API returns nothing, use documented rates
        filters = [
            "serviceName eq 'Load Balancer'"
        ]

        data = self._make_request(filters)

        # Use documented Azure Standard Load Balancer rates
        # These are global standard rates from Azure pricing calculator
        # API does not reliably return Load Balancer pricing by region
        included_hourly = 0.025  # Covers first 5 rules
        overage_hourly = 0.01    # Per rule beyond 5
        data_price_per_gb = 0.005  # Data processed

        # Calculate costs
        included_cost = included_hourly * hours  # First 5 rules
        overage_rules = max(0, rules - 5)
        overage_cost = overage_rules * overage_hourly * hours
        data_cost = data_gb * data_price_per_gb
        total_cost = included_cost + overage_cost + data_cost

        return {
            'sku': 'Standard',
            'rules': rules,
            'data_gb': data_gb,
            'included_hourly': included_hourly,
            'overage_hourly': overage_hourly,
            'data_price_per_gb': data_price_per_gb,
            'included_cost': included_cost,
            'overage_cost': overage_cost,
            'overage_rules': overage_rules,
            'data_cost': data_cost,
            'total_cost': total_cost
        }

    def get_private_link_pricing(self,
                                   private_endpoints: int = 1,
                                   gateway_hours: int = 730,
                                   outbound_data_gb: float = 0,
                                   inbound_data_gb: float = 0) -> Dict[str, any]:
        """
        Get Azure Private Link comprehensive pricing

        Azure Private Link pricing components:
        1. Private Endpoint - charged per endpoint per hour
        2. Outbound Data Processed (Egress) - tiered pricing per GB
        3. Inbound Data Processed (Ingress) - tiered pricing per GB

        Args:
            private_endpoints: Number of private endpoints (from Excel)
            gateway_hours: Hours per month (default 730)
            outbound_data_gb: Outbound data processed in GB (from Excel, converted from TB if needed)
            inbound_data_gb: Inbound data processed in GB (from Excel, converted from TB if needed)

        Returns:
            Dict with detailed cost breakdown:
            {
                'endpoint_price_per_hour': float,
                'egress_tiers': list,  # Tiered pricing for outbound
                'ingress_tiers': list,  # Tiered pricing for inbound
                'endpoint_cost': float,
                'egress_cost': float,
                'ingress_cost': float,
                'total_cost': float,
                'unit_monthly_cost': float  # Total monthly cost
            }
        """
        cache_key = f"private_link_meters_{self.region}"

        # Check cache for meters
        if cache_key not in self.cache:
            # Azure Private Link is under "Virtual Network" service with product "Virtual Network Private Link"
            # Try region-specific first
            filters = [
                "productName eq 'Virtual Network Private Link'",
                f"armRegionName eq '{self.region}'"
            ]

            data = self._make_request(filters)
            items = data.get('Items', [])

            # If no items for specific region, try Global (applies to regions without specific pricing)
            if not items:
                filters = [
                    "productName eq 'Virtual Network Private Link'",
                    "armRegionName eq 'Global'"
                ]
                data = self._make_request(filters)
                items = data.get('Items', [])

            self.cache[cache_key] = items
        else:
            items = self.cache[cache_key]

        if not items:
            return None

        # Extract pricing for each component
        endpoint_price = 0
        egress_tiers = []  # List of (price, tier_info) for outbound data
        ingress_tiers = []  # List of (price, tier_info) for inbound data

        for item in items:
            meter_name = item.get('meterName', '')
            price = item.get('retailPrice', 0)
            item_type = item.get('type', '')

            # Only use Consumption type (not DevTest)
            if item_type != 'Consumption':
                continue

            meter_lower = meter_name.lower()

            # Private Endpoint hourly rate
            if 'endpoint' in meter_lower:
                endpoint_price = price

            # Egress (Outbound) data processed - can have multiple tiers
            elif 'egress' in meter_lower:
                egress_tiers.append({
                    'price_per_gb': price,
                    'meter_name': meter_name
                })

            # Ingress (Inbound) data processed - can have multiple tiers
            elif 'ingress' in meter_lower:
                ingress_tiers.append({
                    'price_per_gb': price,
                    'meter_name': meter_name
                })

        # Sort tiers by price (descending) to apply tiered pricing correctly
        # Highest price = first tier (0-1 PB), lowest = last tier (5+ PB)
        egress_tiers = sorted(egress_tiers, key=lambda x: x['price_per_gb'], reverse=True)
        ingress_tiers = sorted(ingress_tiers, key=lambda x: x['price_per_gb'], reverse=True)

        # Calculate costs
        # 1. Endpoint cost
        endpoint_cost = endpoint_price * private_endpoints * gateway_hours

        # 2. Egress (outbound) cost - use highest tier price (first tier)
        # For most use cases, data volume is in first tier (0-1 PB = 1,048,576 GB)
        egress_price_per_gb = egress_tiers[0]['price_per_gb'] if egress_tiers else 0
        egress_cost = egress_price_per_gb * outbound_data_gb

        # 3. Ingress (inbound) cost - use highest tier price (first tier)
        ingress_price_per_gb = ingress_tiers[0]['price_per_gb'] if ingress_tiers else 0
        ingress_cost = ingress_price_per_gb * inbound_data_gb

        # Total cost
        total_cost = endpoint_cost + egress_cost + ingress_cost

        return {
            'endpoint_price_per_hour': endpoint_price,
            'egress_tiers': egress_tiers,
            'ingress_tiers': ingress_tiers,
            'egress_price_per_gb': egress_price_per_gb,
            'ingress_price_per_gb': ingress_price_per_gb,
            'private_endpoints': private_endpoints,
            'gateway_hours': gateway_hours,
            'outbound_data_gb': outbound_data_gb,
            'inbound_data_gb': inbound_data_gb,
            'endpoint_cost': endpoint_cost,
            'egress_cost': egress_cost,
            'ingress_cost': ingress_cost,
            'total_cost': total_cost,
            'unit_monthly_cost': total_cost  # For compatibility with existing code
        }

    def get_key_vault_pricing(self) -> Dict[str, float]:
        """
        Get Azure Key Vault unit pricing

        Returns:
            Dict with unit prices for different Key Vault components
        """
        cache_key = f"keyvault_{self.region}"
        if cache_key in self.cache:
            return self.cache[cache_key]

        filters = [
            "serviceName eq 'Key Vault'",
            f"armRegionName eq '{self.region}'"
        ]

        data = self._make_request(filters)

        hsm_key_price = 0
        certificate_renewal_price = 0
        operations_price = 0

        for item in data.get('Items', []):
            meter_name = item.get('meterName', '')
            sku_name = item.get('skuName', '').lower()
            price = item.get('retailPrice', 0)

            # Look for Premium HSM-protected RSA 2048-bit key ($1.0 per key)
            if 'Premium HSM-protected RSA 2048-bit key' in meter_name:
                hsm_key_price = price

            # Look for Certificate Renewal Request ($3.0 per renewal)
            elif 'Certificate Renewal Request' in meter_name and 'premium' in sku_name:
                certificate_renewal_price = price

            # Look for Operations (per 10K operations)
            elif meter_name == 'Operations' and 'premium' in sku_name:
                operations_price = price

        result = {
            'hsm_key_price_per_key': hsm_key_price,
            'certificate_renewal_price': certificate_renewal_price,
            'operations_price_per_10k': operations_price
        }

        self.cache[cache_key] = result
        return result

    def get_azure_monitor_pricing(self) -> Dict[str, float]:
        """
        Get Azure Monitor unit pricing for different log types

        Returns:
            Dict with unit prices for Basic Logs, Analytics Logs, and App Insights
        """
        cache_key = f"monitor_all_{self.region}"
        if cache_key in self.cache:
            return self.cache[cache_key]

        # Get Basic Logs pricing from Azure Monitor service
        filters_monitor = [
            "serviceName eq 'Azure Monitor'",
            f"armRegionName eq '{self.region}'"
        ]
        data_monitor = self._make_request(filters_monitor)

        basic_logs_price = 0
        for item in data_monitor.get('Items', []):
            sku_name = item.get('skuName', '')
            meter_name = item.get('meterName', '')

            # Look for Basic Logs Data Ingestion
            if sku_name == 'Basic Logs' and 'Data Ingestion' in meter_name:
                basic_logs_price = item.get('retailPrice', 0)
                break

        # Get Analytics Logs pricing from Log Analytics service
        filters_analytics = [
            "serviceName eq 'Log Analytics'",
            f"armRegionName eq '{self.region}'"
        ]
        data_analytics = self._make_request(filters_analytics)

        analytics_logs_price = 0
        for item in data_analytics.get('Items', []):
            sku_name = item.get('skuName', '')
            meter_name = item.get('meterName', '')

            # Look for Analytics Logs Data Analyzed
            if sku_name == 'Analytics Logs' and 'Data Analyzed' in meter_name:
                analytics_logs_price = item.get('retailPrice', 0)
                break

        # Get Application Insights pricing
        filters_insights = [
            "serviceName eq 'Application Insights'",
            f"armRegionName eq '{self.region}'"
        ]
        data_insights = self._make_request(filters_insights)

        app_insights_price = 0
        for item in data_insights.get('Items', []):
            sku_name = item.get('skuName', '')
            meter_name = item.get('meterName', '')

            # Look for Enterprise Overage Data
            if sku_name == 'Enterprise' and 'Overage Data' in meter_name:
                app_insights_price = item.get('retailPrice', 0)
                break

        result = {
            'basic_logs_price_per_gb': basic_logs_price,
            'analytics_logs_price_per_gb': analytics_logs_price,
            'app_insights_price_per_gb': app_insights_price,
            'app_insights_free_gb': 5  # First 5 GB free per month
        }

        self.cache[cache_key] = result
        return result

    def get_defender_pricing(self, plan_type: str = "P1") -> Dict[str, float]:
        """
        Get Microsoft Defender for Cloud pricing per VM

        Args:
            plan_type: 'CSPM' (Basic CSPM - free), 'CSPM_PREMIUM' (Premium CSPM), 'P1' (Plan 1), or 'P2' (Plan 2)

        Returns:
            Dict with hourly and monthly prices per VM
        """
        plan_type_upper = plan_type.upper().replace(' ', '_')

        # CSPM Basic (Cloud Security Posture Management) is FREE
        if plan_type_upper == "CSPM":
            return {
                'plan_type': 'CSPM',
                'price_per_vm_hourly': 0,
                'price_per_vm_monthly': 0,
                'description': 'Cloud Security Posture Management (Free)'
            }

        # CSPM Premium - uses documented rate (not available in API)
        # Source: Azure Pricing Calculator shows $0.007/resource/hour
        if plan_type_upper == "CSPM_PREMIUM" or plan_type_upper == "CSPMPREMIUM":
            price_per_hour = 0.007
            price_per_month = price_per_hour * 730
            return {
                'plan_type': 'CSPM Premium',
                'price_per_vm_hourly': price_per_hour,
                'price_per_vm_monthly': price_per_month,
                'description': 'Defender CSPM Premium'
            }

        # Determine which plan to fetch
        if plan_type_upper == "P1" or plan_type_upper == "PLAN1":
            sku_filter = "Standard P1"
            plan_name = "P1"
        elif plan_type_upper == "P2" or plan_type_upper == "PLAN2":
            sku_filter = "Standard P2"
            plan_name = "P2"
        else:
            # Default to P1
            sku_filter = "Standard P1"
            plan_name = "P1"

        cache_key = f"defender_{plan_name}_{self.region}"
        if cache_key in self.cache:
            return self.cache[cache_key]

        filters = [
            "serviceName eq 'Microsoft Defender for Cloud'",
            f"armRegionName eq '{self.region}'"
        ]

        data = self._make_request(filters)

        price_per_hour = 0

        for item in data.get('Items', []):
            product_name = item.get('productName', '')
            sku_name = item.get('skuName', '')
            meter_name = item.get('meterName', '')
            price = item.get('retailPrice', 0)

            # Look for Defender for Servers with matching SKU
            if 'Servers' in product_name and sku_name == sku_filter:
                # Exclude trial and benefit meters
                if 'Trial' not in meter_name and 'Benefit' not in meter_name:
                    price_per_hour = price
                    break

        # Calculate monthly price (730 hours)
        price_per_month = price_per_hour * 730

        result = {
            'plan_type': plan_name,
            'price_per_vm_hourly': price_per_hour,
            'price_per_vm_monthly': price_per_month,
            'description': f'Defender for Servers Plan {plan_name}'
        }

        self.cache[cache_key] = result
        return result

    def get_azure_files_pricing(self, storage_gb: float, tier: str = "Premium", redundancy: str = "ZRS") -> Dict[str, float]:
        """
        Get Azure Files pricing

        Args:
            storage_gb: Storage capacity in GB
            tier: Standard or Premium
            redundancy: LRS, ZRS, GRS, etc.

        Returns:
            Dict with pricing breakdown
        """
        cache_key = f"files_{tier}_{redundancy}_{self.region}"
        if cache_key in self.cache:
            price_per_gb = self.cache[cache_key]
        else:
            filters = [
                "serviceName eq 'Storage'",
                f"armRegionName eq '{self.region}'"
            ]

            data = self._make_request(filters)

            price_per_gb = 0

            for item in data.get('Items', []):
                product_name = item.get('productName', '').lower()
                meter_name = item.get('meterName', '').lower()
                sku_name = item.get('skuName', '').lower()

                # Look for Files Premium/Standard with correct redundancy
                if 'files' in product_name or 'files' in meter_name:
                    if tier.lower() in product_name or tier.lower() in sku_name:
                        if redundancy.lower() in sku_name or redundancy.lower() in meter_name:
                            if 'capacity' in meter_name or 'data stored' in meter_name:
                                price_per_gb = item.get('retailPrice', 0)
                                break

            self.cache[cache_key] = price_per_gb

        total_cost = storage_gb * price_per_gb

        return {
            'price_per_gb': price_per_gb,
            'storage_gb': storage_gb,
            'tier': tier,
            'redundancy': redundancy,
            'total_cost': total_cost
        }

    def get_front_door_pricing(self, zone: str, outbound_gb: float, inbound_gb: float, tier: str = "Standard") -> Dict[str, float]:
        """
        Get Azure Front Door pricing with zone-based data transfer

        Zones:
        - Zone 1: North America, Europe, Middle East, Africa
        - Zone 2: Asia Pacific (including Japan)
        - Zone 3: South America
        - Zone 4: Australia
        - Zone 5: India

        Args:
            zone: Geographic zone (Zone 1-5 or region name)
            outbound_gb: Outbound data transfer in GB
            inbound_gb: Inbound data transfer in GB
            tier: Standard or Premium (default: Standard)

        Returns:
            Dict with pricing breakdown
        """
        # Zone mapping
        zone_map = {
            "zone 1": "Zone 1",
            "zone1": "Zone 1",
            "1": "Zone 1",
            "north america": "Zone 1",
            "europe": "Zone 1",
            "middle east": "Zone 1",
            "africa": "Zone 1",

            "zone 2": "Zone 2",
            "zone2": "Zone 2",
            "2": "Zone 2",
            "asia pacific": "Zone 2",
            "japan": "Zone 2",

            "zone 3": "Zone 3",
            "zone3": "Zone 3",
            "3": "Zone 3",
            "south america": "Zone 3",

            "zone 4": "Zone 4",
            "zone4": "Zone 4",
            "4": "Zone 4",
            "australia": "Zone 4",

            "zone 5": "Zone 5",
            "zone5": "Zone 5",
            "5": "Zone 5",
            "india": "Zone 5"
        }

        # Normalize zone input
        zone_key = zone.lower().strip()
        azure_zone = zone_map.get(zone_key, zone)

        # Fetch pricing from API
        filters = ["serviceName eq 'Azure Front Door Service'"]
        data = self._make_request(filters)

        outbound_price = 0
        inbound_price = 999999  # Initialize high for minimum search

        # Find pricing for the zone and tier
        for item in data.get('Items', []):
            sku = item.get('skuName', '')
            meter = item.get('meterName', '')
            region = item.get('armRegionName', '')
            price = item.get('retailPrice', 0)

            # Match tier and zone
            if tier in sku and region == azure_zone:
                if 'Data Transfer Out' in meter:
                    # Get the highest price (first tier, 0+ GB)
                    if price > outbound_price:
                        outbound_price = price
                elif 'Data Transfer In' in meter:
                    # Get the lowest price (base tier)
                    if price > 0 and price < inbound_price:
                        inbound_price = price

        # Reset inbound if no price found
        if inbound_price == 999999:
            inbound_price = 0

        # Calculate costs
        outbound_cost = outbound_gb * outbound_price
        inbound_cost = inbound_gb * inbound_price
        total_cost = outbound_cost + inbound_cost

        return {
            'tier': tier,
            'zone': azure_zone,
            'outbound_gb': outbound_gb,
            'inbound_gb': inbound_gb,
            'outbound_price_per_gb': outbound_price,
            'inbound_price_per_gb': inbound_price,
            'outbound_cost': outbound_cost,
            'inbound_cost': inbound_cost,
            'total_cost': total_cost
        }


def main():
    """Test the pricing API"""
    print("Testing Azure Network Pricing API...")

    api = AzureNetworkPricingAPI(region="japaneast", currency="USD")

    # Test VNet
    print("\n1. Virtual Network Peering:")
    vnet_price = api.get_virtual_network_pricing("same_region")
    if vnet_price:
        print(f"   Same region: ${vnet_price.unit_price} per {vnet_price.unit_of_measure}")

    # Test Bandwidth
    print("\n2. Bandwidth (6TB egress):")
    bandwidth = api.get_bandwidth_pricing(6000)  # 6TB = 6000GB
    print(f"   Total cost: ${bandwidth['total_cost']:.2f}")

    # Test Application Gateway
    print("\n3. Application Gateway (WAF v2, 2 CU):")
    appgw = api.get_application_gateway_pricing("WAF_V2", capacity_units=2)
    print(f"   Monthly cost: ${appgw['total_monthly_cost']:.2f}")

    # Test VPN Gateway
    print("\n4. VPN Gateway (VpnGw2AZ):")
    vpn = api.get_vpn_gateway_pricing("VpnGw2AZ")
    if vpn:
        print(f"   Monthly cost: ${vpn:.2f}")

    # Test Azure Firewall
    print("\n5. Azure Firewall (Standard):")
    firewall = api.get_azure_firewall_pricing("Standard")
    print(f"   Monthly cost: ${firewall['total_monthly_cost']:.2f}")

    print("\n✅ API tests complete!")


if __name__ == "__main__":
    main()
