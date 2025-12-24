"""
Azure Network Cost Estimator - Direct Input Approach
No AI required - receives structured component list directly from UI
"""

import os
import pandas as pd
from datetime import datetime
from typing import Dict, List, Optional
from azure_network_pricing_api import AzureNetworkPricingAPI


class NetworkCostEstimatorDirect:
    """Direct Input Network Cost Estimator - No AI Required"""

    def __init__(self):
        """Initialize the Network Cost Estimator"""
        self.pricing_apis = {}  # Cache pricing APIs by region
        self.components_table = []  # Store component-wise results

    def _get_pricing_api(self, region: str) -> AzureNetworkPricingAPI:
        """Get or create pricing API for a region"""
        if region not in self.pricing_apis:
            self.pricing_apis[region] = AzureNetworkPricingAPI(region=region, currency="USD")
        return self.pricing_apis[region]

    def calculate_component_cost(self, component: Dict, primary_region: str = "eastus",
                                  secondary_region: str = "westus") -> Dict:
        """
        Calculate cost for a single component using native Python

        Args:
            component: Component dictionary with all parameters
            primary_region: Primary region selected by user
            secondary_region: Secondary region selected by user

        Returns:
            Dict with pricing details
        """
        service_type = component.get('service_type', '') or ''
        service_type = service_type.strip() if service_type else ''

        # Get region from component and map primary/secondary
        region = component.get('region')

        # If no region specified or empty, default to primary
        if not region or str(region).strip() == '':
            region = primary_region
        else:
            region = str(region).lower().strip()

            # Map primary/secondary to actual regions
            if region == 'primary':
                region = primary_region
            elif region == 'secondary':
                region = secondary_region

        # User-provided quantity
        user_quantity = component.get('quantity', 1)
        if user_quantity is None or user_quantity == '' or user_quantity == 0:
            user_quantity = 1
        else:
            user_quantity = float(user_quantity)

        result = {
            'component_name': component.get('component_name', ''),
            'component_type': service_type,
            'region': region,
            'sku_tier': component.get('sku_tier', ''),
            'quantity': user_quantity,
            'unit_monthly_cost': 0,
            'total_monthly_cost': 0,
            'additional_info': ''
        }

        try:
            api = self._get_pricing_api(region)

            # Handle different component types
            if 'VPN Gateway' in service_type:
                sku = component.get('sku_tier', 'VpnGw2AZ')
                hours = int(component.get('hours', 730))

                monthly_cost = api.get_vpn_gateway_pricing(sku, hours)
                if monthly_cost:
                    result['unit_monthly_cost'] = monthly_cost
                    result['total_monthly_cost'] = monthly_cost * user_quantity
                    result['additional_info'] = f'{sku}, {hours} hours/month'

            elif 'Application Gateway' in service_type:
                tier = component.get('sku_tier', 'WAF_V2')
                hours = int(component.get('hours', 730))
                compute_units = float(component.get('compute_units', 2))
                persistent_connections = int(component.get('persistent_connections', 1000))
                throughput_mbps = float(component.get('throughput_mbps', 1))
                data_transfer_gb = float(component.get('data_transfer_gb', 0))

                pricing = api.get_application_gateway_pricing(
                    tier=tier,
                    compute_units=compute_units,
                    persistent_connections=persistent_connections,
                    throughput_mbps=throughput_mbps,
                    data_transfer_gb=data_transfer_gb,
                    hours=hours
                )

                unit_cost = pricing['total_monthly_cost']
                result['unit_monthly_cost'] = unit_cost
                result['total_monthly_cost'] = unit_cost * user_quantity

                capacity_units = pricing['capacity_units_calculated']
                info_parts = [
                    f"Tier: {tier}",
                    f"Fixed: ${pricing['fixed_cost']:.2f}",
                    f"Capacity Units: {capacity_units:.2f} CU (${pricing['capacity_unit_cost']:.2f})"
                ]
                if data_transfer_gb > 0:
                    info_parts.append(f"Data Transfer: {data_transfer_gb:.2f}GB (${pricing['data_transfer_cost']:.2f})")
                result['additional_info'] = ', '.join(info_parts)

            elif 'Azure Firewall' in service_type or 'Firewall' in service_type:
                tier = component.get('sku_tier', 'Standard')
                hours = int(component.get('hours', 730))
                data_tb = float(component.get('data_processed_tb', 0))

                pricing = api.get_azure_firewall_pricing(tier, hours)
                unit_cost = pricing['deployment_cost']

                if data_tb > 0:
                    data_gb = data_tb * 1024
                    data_cost = data_gb * pricing['data_processed_price_per_gb']
                    unit_cost += data_cost

                result['unit_monthly_cost'] = unit_cost
                result['total_monthly_cost'] = unit_cost * user_quantity
                result['additional_info'] = f'{tier}, {data_tb}TB processed'

            elif 'Load Balancer' in service_type:
                sku = component.get('sku_tier', 'Standard')
                rules_count = int(component.get('rules', 0))
                data_gb = float(component.get('data_gb', 0))
                hours = int(component.get('hours', 730))

                pricing = api.get_load_balancer_pricing(rules_count, data_gb, sku, hours)
                total_cost = pricing['total_cost']

                result['unit_monthly_cost'] = total_cost
                result['total_monthly_cost'] = total_cost * user_quantity

                if sku.lower() == 'basic':
                    result['additional_info'] = f'Basic (Free), {rules_count} rules, {data_gb}GB data'
                else:
                    result['additional_info'] = (
                        f"{sku}, {rules_count} rules, {data_gb}GB data @ ${pricing['data_price_per_gb']}/GB"
                    )

            elif 'Bandwidth' in service_type or 'Data Transfer' in service_type:
                data_transfer_gb = float(component.get('data_transfer_gb', 0))
                routing_preference = component.get('routing_preference', 'MGN')

                if data_transfer_gb > 0:
                    pricing = api.get_bandwidth_pricing(data_transfer_gb, routing_preference)
                    total_cost = pricing['total_cost']

                    result['unit_monthly_cost'] = total_cost
                    result['total_monthly_cost'] = total_cost
                    result['quantity'] = 1
                    result['additional_info'] = f'{data_transfer_gb:.2f} GB Internet Egress via {routing_preference}'

            elif 'Virtual Network' in service_type or 'VNet Peering' in service_type:
                source_region = component.get('source_region') or region
                destination_region = component.get('destination_region') or region
                data_gb = float(component.get('data_gb', 0))

                if data_gb > 0:
                    pricing = api.get_virtual_network_peering_pricing(source_region, destination_region, data_gb)
                    total_cost = pricing['total_cost']

                    result['unit_monthly_cost'] = total_cost
                    result['total_monthly_cost'] = total_cost * user_quantity
                    result['additional_info'] = (
                        f"{pricing['peering_type']}: {source_region} <-> {destination_region}, {data_gb}GB"
                    )

            elif 'Private Link' in service_type or 'Private Endpoint' in service_type:
                endpoint_count = int(component.get('private_endpoints', 1))
                gateway_hours = int(component.get('hours', 730))
                outbound_data_gb = float(component.get('outbound_data_gb', 0))
                inbound_data_gb = float(component.get('inbound_data_gb', 0))

                pricing_result = api.get_private_link_pricing(
                    private_endpoints=endpoint_count,
                    gateway_hours=gateway_hours,
                    outbound_data_gb=outbound_data_gb,
                    inbound_data_gb=inbound_data_gb
                )

                if pricing_result:
                    total_cost = pricing_result['total_cost']
                    result['unit_monthly_cost'] = total_cost
                    result['total_monthly_cost'] = total_cost * user_quantity

                    result['additional_info'] = (
                        f'{endpoint_count} endpoints, {gateway_hours}h, '
                        f'Egress: {outbound_data_gb}GB, Ingress: {inbound_data_gb}GB'
                    )

            elif 'Public IP' in service_type or 'IP Address' in service_type:
                ip_type = component.get('sku_tier', 'Standard')
                static_ip_count = int(component.get('static_ip_count', 0))
                ip_prefix_count = int(component.get('ip_prefix_count', 0))
                gateway_hours = int(component.get('hours', 730))

                pricing_result = api.get_public_ip_pricing(
                    ip_type=ip_type,
                    static_ip_count=static_ip_count,
                    ip_prefix_count=ip_prefix_count,
                    gateway_hours=gateway_hours
                )

                if pricing_result:
                    total_cost = pricing_result['total_cost']
                    result['unit_monthly_cost'] = total_cost
                    result['total_monthly_cost'] = total_cost * user_quantity

                    info_parts = [f'{ip_type}', f'{gateway_hours}h']
                    if static_ip_count > 0:
                        info_parts.append(f'{static_ip_count} Static IPs')
                    if ip_prefix_count > 0:
                        info_parts.append(f'{ip_prefix_count} IP Prefixes')
                    result['additional_info'] = ', '.join(info_parts)

            elif 'Key Vault' in service_type:
                hsm_keys = int(component.get('hsm_keys', 0))
                renewals = int(component.get('renewals', 0))

                pricing = api.get_key_vault_pricing()

                hsm_price_per_key = pricing['hsm_key_price_per_key']
                renewal_price = pricing['certificate_renewal_price']

                hsm_cost = hsm_keys * hsm_price_per_key
                renewal_cost = renewals * renewal_price
                total_cost = hsm_cost + renewal_cost

                result['unit_monthly_cost'] = total_cost
                result['total_monthly_cost'] = total_cost * user_quantity
                result['additional_info'] = f'{hsm_keys} HSM keys, {renewals} renewals'

            elif 'Azure Monitor' in service_type or 'Monitor' in service_type:
                vm_count = int(component.get('vm_count', 1))
                basic_log_mb = float(component.get('basic_log_mb', 0))
                analytics_log_mb = float(component.get('analytics_log_mb', 0))
                app_insights_gb = float(component.get('app_insights_gb', 0))

                pricing = api.get_azure_monitor_pricing()

                # Calculate costs
                basic_daily_gb = (basic_log_mb * vm_count) / 1024
                basic_monthly_gb = basic_daily_gb * 30
                basic_logs_cost = basic_monthly_gb * pricing['basic_logs_price_per_gb']

                analytics_daily_gb = (analytics_log_mb * vm_count) / 1024
                analytics_monthly_gb = analytics_daily_gb * 30
                analytics_logs_cost = analytics_monthly_gb * pricing['analytics_logs_price_per_gb']

                app_insights_monthly_gb = app_insights_gb * 30
                app_insights_billable_gb = max(0, app_insights_monthly_gb - pricing['app_insights_free_gb'])
                app_insights_cost = app_insights_billable_gb * pricing['app_insights_price_per_gb']

                total_cost = basic_logs_cost + analytics_logs_cost + app_insights_cost

                result['unit_monthly_cost'] = total_cost
                result['total_monthly_cost'] = total_cost * user_quantity
                result['additional_info'] = (
                    f'{vm_count} VMs, Basic: {basic_monthly_gb:.2f}GB, '
                    f'Analytics: {analytics_monthly_gb:.2f}GB, App Insights: {app_insights_billable_gb:.2f}GB'
                )

            elif 'Defender' in service_type:
                vm_count = int(component.get('vm_count', 1))
                plan_type = component.get('plan_type', 'P1')

                pricing = api.get_defender_pricing(plan_type)

                price_per_vm_monthly = pricing['price_per_vm_monthly']
                total_cost = vm_count * price_per_vm_monthly

                result['unit_monthly_cost'] = price_per_vm_monthly
                result['total_monthly_cost'] = total_cost * user_quantity
                result['additional_info'] = f'{vm_count} VMs, {pricing["description"]}'

            elif 'Azure Files' in service_type or 'Files' in service_type:
                storage_gb = float(component.get('storage_gb', 0))
                tier = component.get('tier', 'Premium')
                redundancy = component.get('redundancy', 'ZRS')

                pricing = api.get_azure_files_pricing(storage_gb, tier, redundancy)

                result['unit_monthly_cost'] = pricing['price_per_gb']
                result['total_monthly_cost'] = pricing['total_cost'] * user_quantity
                result['additional_info'] = f'{storage_gb}GB, {tier} {redundancy}'

            elif 'Front Door' in service_type:
                tier = component.get('sku_tier', 'Standard')
                zone = component.get('zone', '1')
                outbound_gb = float(component.get('outbound_gb', 0))
                inbound_gb = float(component.get('inbound_gb', 0))

                pricing = api.get_front_door_pricing(zone, outbound_gb, inbound_gb, tier)

                total_cost = pricing['total_cost']
                result['unit_monthly_cost'] = total_cost
                result['total_monthly_cost'] = total_cost * user_quantity
                result['additional_info'] = (
                    f"{tier}, {pricing['zone']}, Out: {outbound_gb}GB, In: {inbound_gb}GB"
                )

        except Exception as e:
            print(f"WARNING: Error calculating cost for {service_type}: {e}")
            result['additional_info'] = f'Error: {str(e)}'

        return result

    def estimate_costs(self, components: List[Dict], primary_region: str = "eastus",
                       secondary_region: str = "westus", margin_percentage: float = 20) -> Dict:
        """
        Estimate network costs from component list

        Args:
            components: List of component dictionaries with all parameters
            primary_region: Primary Azure region
            secondary_region: Secondary Azure region
            margin_percentage: Margin percentage to apply (default 20%)

        Returns:
            Dict with cost estimation results
        """
        # Reset components table
        self.components_table = []

        print(f"\nCalculating costs for {len(components)} components...")

        for i, component in enumerate(components, 1):
            comp_name = component.get('component_name', 'Unknown')
            print(f"   [{i}/{len(components)}] Processing: {comp_name}")

            result = self.calculate_component_cost(component, primary_region, secondary_region)
            self.components_table.append(result)

        # Calculate summary
        total_monthly = sum(c['total_monthly_cost'] for c in self.components_table)
        margin = margin_percentage / 100
        margin_amount = total_monthly * margin
        total_with_margin = total_monthly + margin_amount
        total_annual = total_with_margin * 12

        return {
            "success": True,
            "total_components": len(self.components_table),
            "total_monthly_cost": total_monthly,
            "margin_amount": margin_amount,
            "total_with_margin": total_with_margin,
            "total_annual_cost": total_annual,
            "components": self.components_table
        }

    def generate_excel_output(self, output_dir: str = "output", margin_percentage: float = 20) -> str:
        """Generate Excel output with all results"""
        os.makedirs(output_dir, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        excel_filename = f"network_cost_estimate_{timestamp}.xlsx"
        excel_output_path = os.path.join(output_dir, excel_filename)

        # Calculate totals
        total_monthly_cost = sum(c['total_monthly_cost'] for c in self.components_table)
        margin = margin_percentage / 100
        margin_amount = total_monthly_cost * margin
        total_with_margin = total_monthly_cost + margin_amount
        total_annual = total_with_margin * 12

        # Create Excel writer
        with pd.ExcelWriter(excel_output_path, engine='openpyxl') as writer:
            # Sheet 1: Component-wise breakdown
            df_components = pd.DataFrame(self.components_table)
            df_components.to_excel(writer, sheet_name='Cost Breakdown', index=False)

            # Sheet 2: Summary
            summary_data = {
                'Description': [
                    'Total Azure Infrastructure Cost (Monthly)',
                    f'Margin ({int(margin_percentage)}%)',
                    'Total Monthly Cost with Margin',
                    'Total Annual Cost'
                ],
                'Amount (USD)': [
                    f'${total_monthly_cost:,.2f}',
                    f'${margin_amount:,.2f}',
                    f'${total_with_margin:,.2f}',
                    f'${total_annual:,.2f}'
                ]
            }
            df_summary = pd.DataFrame(summary_data)
            df_summary.to_excel(writer, sheet_name='Summary', index=False)

            # Sheet 3: Metadata
            metadata = {
                'Field': ['Report Generated', 'Total Components'],
                'Value': [
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    str(len(self.components_table))
                ]
            }
            df_metadata = pd.DataFrame(metadata)
            df_metadata.to_excel(writer, sheet_name='Metadata', index=False)

            # Adjust column widths
            for sheet_name in writer.sheets:
                worksheet = writer.sheets[sheet_name]
                for column in worksheet.columns:
                    max_length = 0
                    column_letter = column[0].column_letter
                    for cell in column:
                        try:
                            if len(str(cell.value)) > max_length:
                                max_length = len(str(cell.value))
                        except:
                            pass
                    adjusted_width = min(max_length + 2, 50)
                    worksheet.column_dimensions[column_letter].width = adjusted_width

        print(f"\nResults saved to: {excel_output_path}")
        return excel_output_path
