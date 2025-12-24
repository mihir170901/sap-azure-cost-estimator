"""
Azure Backup Cost Calculator
Reads VM and Storage mapping CSVs and calculates backup costs independently
"""

import pandas as pd
import os
from typing import Dict, List, Optional
from datetime import datetime
from azure_backup_pricing_api import AzureBackupPricingAPI


class AzureBackupCalculator:
    """
    Calculate Azure Backup costs based on Storage mapping results

    Reads:
    - output/storage_mapping_results.csv (contains all required data)

    Calculates backup costs for:
    - SAP HANA VMs (based on RAM from Azure SKU)
    - Non-HANA VMs (based on provisioned storage)

    Processing:
    - Processes all rows as-is (no deduplication)
    - Rows with quantity = 0 will have $0 cost
    - Rows with quantity > 1 will multiply unit cost by quantity
    - User manages duplicates and data in their CSV
    """

    def __init__(self, storage_csv_path: str,
                 region: str = "eastus", currency: str = "USD"):
        """
        Initialize Backup Calculator

        Args:
            storage_csv_path: Path to storage mapping results CSV
                              (contains all required data: vm_name, database_type,
                               ram_gb, provisioned_storage_gb, quantity)
            region: Azure region
            currency: Currency code
        """
        self.storage_csv_path = storage_csv_path
        self.region = region
        self.currency = currency

        # Initialize pricing API
        self.pricing_api = AzureBackupPricingAPI(region=region, currency=currency)

        # Load data
        self.storage_df = None
        self.backup_df = None
        self.results = []

    def load_data(self) -> bool:
        """
        Load storage mapping CSV

        Storage CSV contains all required data:
        - vm_name, database_type, quantity, environment
        - ram_gb (from Azure SKU) - for HANA backup
        - provisioned_storage_gb - for App Server backup

        Process all rows as-is (no deduplication):
        - If quantity = 0, cost will be 0
        - If quantity = 2, unit cost will be multiplied by 2
        - User manages duplicates in their CSV

        Returns:
            True if successful, False otherwise
        """
        try:
            # Check if file exists
            if not os.path.exists(self.storage_csv_path):
                print(f"ERROR: Storage mapping file not found: {self.storage_csv_path}")
                return False

            # Load storage CSV - process all rows as-is
            self.backup_df = pd.read_csv(self.storage_csv_path)

            print(f"[OK] Loaded {len(self.backup_df)} rows from {self.storage_csv_path}")

            # Show summary stats
            zero_quantity = len(self.backup_df[self.backup_df['quantity'] == 0])
            non_zero_quantity = len(self.backup_df[self.backup_df['quantity'] > 0])

            print(f"[OK] Processing all {len(self.backup_df)} rows")
            print(f"     - Rows with quantity > 0: {non_zero_quantity}")
            print(f"     - Rows with quantity = 0: {zero_quantity} (will have $0 cost)")

            return True

        except Exception as e:
            print(f"ERROR loading data: {e}")
            import traceback
            traceback.print_exc()
            return False

    def calculate_backup_costs(self, retention_policy: Optional[Dict] = None,
                               non_hana_config: Optional[Dict] = None) -> Dict:
        """
        Calculate backup costs for all VMs

        Default retention policies (if not provided):
        - HANA VMs: Daily(7), Weekly(2), Monthly(1), Yearly(1), Log(7)
        - Standard VMs: Daily(7), Weekly(2), Monthly(1), Yearly(1)
        - Non-HANA DB VMs: Use non_hana_config

        Args:
            retention_policy: Optional custom retention policy for HANA and Standard VMs
                {
                    'daily_retention_days': 7,
                    'weekly_retention_weeks': 2,
                    'monthly_retention_months': 1,
                    'yearly_retention_years': 1,
                    'log_retention_days': 7  # Only for HANA VMs
                }
            non_hana_config: Optional custom config for Non-HANA DB VMs
                {
                    'compression': 0.5,
                    'disk_backup_days': 1,
                    'daily_retention_days': 7,
                    'weekly_retention_weeks': 2,
                    'monthly_retention_months': 3,
                    'os_disk_gb': 64,
                    'swap_fs_gb': 64,
                    'usr_sap_gb': 128
                }

        Returns:
            Dict with summary and detailed results
        """
        if self.backup_df is None or len(self.backup_df) == 0:
            return {
                'success': False,
                'error': 'No data loaded. Call load_data() first.'
            }

        print(f"\n=== Calculating Backup Costs ===")
        if retention_policy:
            print(f"Using custom retention policy: {retention_policy}")
        else:
            print("Using default retention policies")

        if non_hana_config:
            print(f"Using custom Non-HANA DB config: {non_hana_config}")
        else:
            print("Using default Non-HANA DB configuration")

        self.results = []

        for index, row in self.backup_df.iterrows():
            row_id = row.get('row_id', index)  # Use row_id if available, fallback to index
            vm_name = row['vm_name']
            database_type = row['database_type']
            ram_gb = row['ram_gb']
            storage_gb = row['provisioned_storage_gb']
            quantity_raw = row['quantity']
            environment = row.get('environment', 'Production')

            # Handle NaN/empty values
            import math

            # Handle NaN/empty storage values - convert to 0
            if isinstance(storage_gb, float) and math.isnan(storage_gb):
                storage_gb = 0

            # Handle NaN/empty/zero quantity values - skip row
            if isinstance(quantity_raw, float) and math.isnan(quantity_raw):
                print(f"\nWARNING: Skipping {vm_name} - Invalid quantity (empty in Excel)")
                continue

            quantity = int(quantity_raw)
            if quantity <= 0:
                print(f"\nWARNING: Skipping {vm_name} - Invalid quantity ({quantity})")
                continue

            print(f"\nProcessing: {vm_name} ({database_type})")

            # Determine VM type
            db_type_upper = str(database_type).upper()

            if 'HANA' in db_type_upper:
                # SAP HANA VM
                result = self._calculate_hana_backup(
                    row_id, vm_name, database_type, ram_gb, quantity, environment, retention_policy
                )
            elif any(db in db_type_upper for db in ['ORACLE', 'SQL', 'MSSQL', 'ASE', 'SYBASE']):
                # Non-HANA DB VM (Oracle, SQL Server, ASE)
                result = self._calculate_non_hana_db_backup(
                    row_id, vm_name, database_type, ram_gb, storage_gb, quantity, environment, non_hana_config
                )
            else:
                # Standard Application VM
                result = self._calculate_standard_backup(
                    row_id, vm_name, database_type, ram_gb, storage_gb, quantity, environment, retention_policy
                )

            self.results.append(result)

        # Calculate summary
        summary = self._calculate_summary()

        return {
            'success': True,
            'summary': summary,
            'details': self.results
        }

    def _calculate_hana_backup(self, row_id: int, vm_name: str, database_type: str,
                                ram_gb: float, quantity: int,
                                environment: str, retention_policy: Optional[Dict] = None) -> Dict:
        """
        Calculate backup costs for SAP HANA VM

        Default HANA retention policy (if not provided):
        - Daily: 7 days, Weekly: 2 weeks, Monthly: 1 month,
          Yearly: 1 year, Log: 7 days

        Args:
            vm_name: VM name
            database_type: Database type
            ram_gb: RAM in GB (from Azure SKU)
            quantity: Number of instances
            environment: Production/Non-Production
            retention_policy: Optional custom retention policy

        Returns:
            Dict with backup cost details
        """
        # Get HANA backup pricing from API (per server)
        pricing = self.pricing_api.get_hana_backup_pricing(ram_gb, num_servers=1)

        # Check if pricing is available
        if not pricing.get('pricing_available', False):
            return {
                'row_id': row_id,
                'vm_name': vm_name,
                'vm_type': 'HANA',
                'database_type': database_type,
                'ram_gb': ram_gb,
                'storage_gb': 'N/A',
                'quantity': quantity,
                'environment': environment,
                'error': pricing.get('error', 'Pricing not available'),
                'pricing_available': False,
                'currency': self.currency,
                'backup_storage_gb': 0,
                'snapshot_storage_gb': 0,
                'total_monthly_cost': 0
            }

        # Protected Instance cost (per VM per month)
        protected_instance_cost = pricing['protected_instance_price_per_server']

        # Calculate backup storage based on retention policy
        # Use custom retention policy if provided, otherwise use default
        storage_calc = self.pricing_api.calculate_hana_backup_storage(ram_gb, retention_policy)

        # Backup storage cost (Standard Tier only for HANA)
        backup_storage_gb = storage_calc['total_backup_storage_gb']
        backup_storage_price_per_gb = pricing['backup_storage_price_per_gb']
        backup_storage_cost = backup_storage_gb * backup_storage_price_per_gb

        # Total monthly cost per VM
        unit_monthly_cost = protected_instance_cost + backup_storage_cost

        # Total cost for all instances
        total_monthly_cost = unit_monthly_cost * quantity

        return {
            'row_id': row_id,
            'vm_name': vm_name,
            'vm_type': 'HANA',
            'database_type': database_type,
            'ram_gb': ram_gb,
            'storage_gb': 'N/A',
            'quantity': quantity,
            'environment': environment,
            'protected_instance_cost': protected_instance_cost,
            'backup_storage_gb': backup_storage_gb,
            'backup_storage_cost': backup_storage_cost,
            'snapshot_storage_gb': 0,  # Not applicable for HANA
            'snapshot_cost': 0,  # Not applicable for HANA
            'archive_storage_gb': 0,  # Not applicable for HANA
            'archive_cost': 0,  # Not applicable for HANA
            'unit_monthly_cost': unit_monthly_cost,
            'total_monthly_cost': total_monthly_cost,
            'pricing_available': True,
            'currency': self.currency
        }

    def _calculate_standard_backup(self, row_id: int, vm_name: str, database_type: str,
                                    ram_gb: float, storage_gb: float, quantity: int,
                                    environment: str, retention_policy: Optional[Dict] = None) -> Dict:
        """
        Calculate backup costs for standard VMs (Non-HANA DB, Application)

        Default VM retention policy (if not provided, same as HANA):
        - Daily: 7 days, Weekly: 2 weeks, Monthly: 1 month, Yearly: 1 year

        Args:
            vm_name: VM name
            database_type: Database type
            ram_gb: RAM in GB (from Storage CSV)
            storage_gb: Provisioned storage in GB (from Storage CSV)
            quantity: Number of instances
            environment: Production/Non-Production
            retention_policy: Optional custom retention policy

        Returns:
            Dict with backup cost details
        """
        # Get VM backup pricing from API (based on disk size)
        pricing = self.pricing_api.get_vm_backup_pricing(storage_gb)

        # Check if pricing is available
        if not pricing.get('pricing_available', False):
            return {
                'row_id': row_id,
                'vm_name': vm_name,
                'vm_type': 'Standard',
                'database_type': database_type,
                'ram_gb': ram_gb,
                'storage_gb': storage_gb,
                'quantity': quantity,
                'environment': environment,
                'error': pricing.get('error', 'Pricing not available'),
                'pricing_available': False,
                'currency': self.currency,
                'backup_storage_gb': 0,
                'snapshot_storage_gb': 0,
                'total_monthly_cost': 0
            }

        # Protected Instance cost (per VM per month, tiered by disk size)
        protected_instance_cost = pricing['protected_instance_price']

        # Calculate backup storage based on retention policy
        # Use custom retention policy if provided, otherwise use default
        storage_calc = self.pricing_api.calculate_vm_backup_storage(storage_gb, retention_policy)

        # Standard Tier backup storage cost
        standard_tier_gb = storage_calc['standard_tier_storage_gb']
        standard_tier_cost = standard_tier_gb * pricing['standard_storage_price_per_gb']

        # Archive Tier backup storage cost
        archive_tier_gb = storage_calc['archive_tier_storage_gb']
        archive_tier_cost = archive_tier_gb * pricing['archive_storage_price_per_gb']

        # Snapshot storage cost
        snapshot_gb = storage_calc['snapshot_storage_gb']
        snapshot_cost = snapshot_gb * pricing['snapshot_price_per_gb']

        # Total backup storage cost (Standard + Archive only, snapshot separate)
        backup_storage_cost = standard_tier_cost + archive_tier_cost

        # Total monthly cost per VM
        unit_monthly_cost = protected_instance_cost + backup_storage_cost + snapshot_cost

        # Total cost for all instances
        total_monthly_cost = unit_monthly_cost * quantity

        return {
            'row_id': row_id,
            'vm_name': vm_name,
            'vm_type': 'Standard',
            'database_type': database_type,
            'ram_gb': ram_gb,
            'storage_gb': storage_gb,
            'quantity': quantity,
            'environment': environment,
            'protected_instance_cost': protected_instance_cost,
            'standard_tier_storage_gb': standard_tier_gb,
            'standard_tier_cost': standard_tier_cost,
            'archive_storage_gb': archive_tier_gb,
            'archive_cost': archive_tier_cost,
            'snapshot_storage_gb': snapshot_gb,
            'snapshot_cost': snapshot_cost,
            'backup_storage_gb': standard_tier_gb + archive_tier_gb,  # For summary
            'backup_storage_cost': backup_storage_cost,
            'unit_monthly_cost': unit_monthly_cost,
            'total_monthly_cost': total_monthly_cost,
            'pricing_available': True,
            'currency': self.currency
        }

    def _calculate_non_hana_db_backup(self, row_id: int, vm_name: str, database_type: str,
                                       ram_gb: float, storage_gb: float, quantity: int,
                                       environment: str, non_hana_config: Optional[Dict] = None) -> Dict:
        """
        Calculate backup costs for Non-HANA DB VMs (Oracle, SQL Server, ASE)

        Uses storage distributed across Premium SSD, Standard SSD, and Blob Storage
        Maps to actual disk SKUs for accurate pricing

        Default configuration:
        - Compression: 0.5 (50%)
        - Disk backup days: 1
        - Daily retention days: 7
        - Weekly retention weeks: 2
        - Monthly retention months: 3
        - OS Disk: 64 GB, SWAP FS: 64 GB, USR/SAP: 128 GB

        Args:
            vm_name: VM name
            database_type: Database type (Oracle, SQL Server, ASE)
            ram_gb: RAM in GB (from Storage CSV)
            storage_gb: Provisioned storage in GB (from Storage CSV)
            quantity: Number of instances
            environment: Production/Non-Production
            non_hana_config: Optional custom configuration

        Returns:
            Dict with backup cost details
        """
        # Get Non-HANA DB backup pricing from API (with storage mapping to SKUs)
        pricing = self.pricing_api.get_non_hana_db_backup_pricing(storage_gb, non_hana_config)

        # Check if pricing is available
        if not pricing.get('pricing_available', False):
            return {
                'row_id': row_id,
                'vm_name': vm_name,
                'vm_type': 'Non-HANA DB',
                'database_type': database_type,
                'ram_gb': ram_gb,
                'storage_gb': storage_gb,
                'quantity': quantity,
                'environment': environment,
                'error': pricing.get('error', 'Pricing not available'),
                'pricing_available': False,
                'currency': self.currency,
                'backup_storage_gb': 0,
                'snapshot_storage_gb': 0,
                'total_monthly_cost': 0
            }

        # Calculate backup storage distribution
        storage_calc = self.pricing_api.calculate_non_hana_db_backup_storage(storage_gb, non_hana_config)

        # Extract storage amounts (per VM)
        premium_ssd_gb_per_vm = storage_calc['premium_ssd_gb']
        standard_ssd_gb_per_vm = storage_calc['standard_ssd_gb']
        blob_storage_gb = storage_calc['blob_storage_gb']  # Already accounts for quantity

        # Multi-disk pricing - total price already includes all disks in the set
        premium_ssd_cost_per_vm = pricing['premium_ssd_total_price']
        standard_ssd_cost_per_vm = pricing['standard_ssd_total_price']
        blob_storage_cost = blob_storage_gb * pricing['blob_storage_price_per_gb']  # Already accounts for quantity

        # Total monthly cost per VM
        unit_monthly_cost = premium_ssd_cost_per_vm + standard_ssd_cost_per_vm + (blob_storage_cost / quantity)

        # Total cost and storage for all instances (multiply by quantity for Premium and Standard SSD only)
        total_monthly_cost = unit_monthly_cost * quantity
        total_premium_ssd_gb = premium_ssd_gb_per_vm * quantity
        total_standard_ssd_gb = standard_ssd_gb_per_vm * quantity
        total_blob_storage_gb = blob_storage_gb  # Already multiplied
        total_premium_ssd_cost = premium_ssd_cost_per_vm * quantity
        total_standard_ssd_cost = standard_ssd_cost_per_vm * quantity
        total_blob_storage_cost = blob_storage_cost  # Already multiplied

        return {
            'row_id': row_id,
            'vm_name': vm_name,
            'vm_type': 'Non-HANA DB',
            'database_type': database_type,
            'ram_gb': ram_gb,
            'storage_gb': storage_gb,
            'quantity': quantity,
            'environment': environment,
            # Premium SSD multi-disk configuration
            'premium_ssd_sku': pricing['premium_ssd_sku'],
            'premium_ssd_num_disks': pricing['premium_ssd_num_disks'],
            'premium_ssd_size_per_disk_gb': pricing['premium_ssd_size_per_disk_gb'],
            'premium_ssd_total_size_gb': pricing['premium_ssd_total_size_gb'],
            'premium_ssd_spillage_gb': pricing['premium_ssd_spillage_gb'],
            'premium_ssd_disk_size_gb': pricing['premium_ssd_disk_size_gb'],  # Backward compatibility
            'premium_ssd_gb': total_premium_ssd_gb,
            'premium_ssd_cost': total_premium_ssd_cost,
            # Standard SSD multi-disk configuration
            'standard_ssd_sku': pricing['standard_ssd_sku'],
            'standard_ssd_num_disks': pricing['standard_ssd_num_disks'],
            'standard_ssd_size_per_disk_gb': pricing['standard_ssd_size_per_disk_gb'],
            'standard_ssd_total_size_gb': pricing['standard_ssd_total_size_gb'],
            'standard_ssd_spillage_gb': pricing['standard_ssd_spillage_gb'],
            'standard_ssd_disk_size_gb': pricing['standard_ssd_disk_size_gb'],  # Backward compatibility
            'standard_ssd_gb': total_standard_ssd_gb,
            'standard_ssd_cost': total_standard_ssd_cost,
            # Blob storage
            'blob_storage_gb': total_blob_storage_gb,
            'blob_storage_cost': total_blob_storage_cost,
            # Summary fields
            'backup_storage_gb': total_premium_ssd_gb + total_standard_ssd_gb + total_blob_storage_gb,  # For summary
            'snapshot_storage_gb': 0,  # Not applicable
            'snapshot_cost': 0,  # Not applicable
            'unit_monthly_cost': unit_monthly_cost,
            'total_monthly_cost': total_monthly_cost,
            'pricing_available': True,
            'currency': self.currency,
            'storage_breakdown': {
                'sql_disk_backup': storage_calc['sql_disk_backup'],
                'daily_backup_retention_blob': storage_calc['daily_backup_retention_blob'],
                'weekly_full_backup_blob': storage_calc['weekly_full_backup_blob'],
                'os_backup_weekly_blob': storage_calc['os_backup_weekly_blob'],
                'monthly_backup_blob': storage_calc['monthly_backup_blob']
            }
        }

    def _calculate_summary(self) -> Dict:
        """
        Calculate summary statistics

        Returns:
            Dict with summary data
        """
        if not self.results:
            return {}

        total_vms = sum(r['quantity'] for r in self.results)
        total_hana_vms = sum(r['quantity'] for r in self.results if r['vm_type'] == 'HANA')
        total_non_hana_db_vms = sum(r['quantity'] for r in self.results if r['vm_type'] == 'Non-HANA DB')
        total_standard_vms = sum(r['quantity'] for r in self.results if r['vm_type'] == 'Standard')

        total_monthly_cost = sum(r['total_monthly_cost'] for r in self.results)
        total_annual_cost = total_monthly_cost * 12

        hana_monthly_cost = sum(r['total_monthly_cost'] for r in self.results if r['vm_type'] == 'HANA')
        non_hana_db_monthly_cost = sum(r['total_monthly_cost'] for r in self.results if r['vm_type'] == 'Non-HANA DB')
        standard_monthly_cost = sum(r['total_monthly_cost'] for r in self.results if r['vm_type'] == 'Standard')

        total_backup_storage_gb = sum(r['backup_storage_gb'] for r in self.results)
        total_snapshot_storage_gb = sum(r['snapshot_storage_gb'] for r in self.results)

        return {
            'total_vms': total_vms,
            'hana_vms': total_hana_vms,
            'non_hana_db_vms': total_non_hana_db_vms,
            'standard_vms': total_standard_vms,
            'total_monthly_cost': total_monthly_cost,
            'total_annual_cost': total_annual_cost,
            'hana_monthly_cost': hana_monthly_cost,
            'non_hana_db_monthly_cost': non_hana_db_monthly_cost,
            'standard_monthly_cost': standard_monthly_cost,
            'total_backup_storage_gb': total_backup_storage_gb,
            'total_snapshot_storage_gb': total_snapshot_storage_gb,
            'currency': self.currency
        }

    def export_to_csv(self, output_path: str = "output/backup_cost_results.csv"):
        """
        Export backup cost results to CSV

        Args:
            output_path: Path to output CSV file
        """
        if not self.results:
            print("No results to export")
            return

        # Create output directory if not exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        # Convert results to DataFrame
        df = pd.DataFrame(self.results)

        # Reorder columns
        column_order = [
            'vm_name', 'vm_type', 'database_type', 'environment', 'quantity',
            'ram_gb', 'storage_gb',
            'protected_instance_cost', 'backup_storage_gb', 'backup_storage_cost',
            'snapshot_storage_gb', 'snapshot_cost',
            'unit_monthly_cost', 'total_monthly_cost',
            'pricing_available', 'currency'
        ]

        # Only include columns that exist
        column_order = [col for col in column_order if col in df.columns]
        df = df[column_order]

        # Export
        df.to_csv(output_path, index=False)
        print(f"\n✓ Backup costs exported to: {output_path}")

        return output_path

    def generate_excel_report(self, output_path: str = "output/backup_cost_report.xlsx"):
        """
        Generate comprehensive Excel report with backup costs

        Args:
            output_path: Path to output Excel file
        """
        if not self.results:
            print("No results to export")
            return

        # Create output directory if not exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        summary = self._calculate_summary()

        with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
            # Sheet 1: Summary
            summary_data = {
                'Metric': [
                    'Total VMs',
                    'HANA VMs',
                    'Standard VMs',
                    'Total Monthly Cost',
                    'HANA Monthly Cost',
                    'Standard Monthly Cost',
                    'Total Annual Cost',
                    'Total Backup Storage (GB)',
                    'Total Snapshot Storage (GB)',
                    'Currency'
                ],
                'Value': [
                    summary['total_vms'],
                    summary['hana_vms'],
                    summary['standard_vms'],
                    f"${summary['total_monthly_cost']:,.2f}",
                    f"${summary['hana_monthly_cost']:,.2f}",
                    f"${summary['standard_monthly_cost']:,.2f}",
                    f"${summary['total_annual_cost']:,.2f}",
                    f"{summary['total_backup_storage_gb']:,.2f}",
                    f"{summary['total_snapshot_storage_gb']:,.2f}",
                    summary['currency']
                ]
            }
            df_summary = pd.DataFrame(summary_data)
            df_summary.to_excel(writer, sheet_name='Summary', index=False)

            # Sheet 2: Detailed Costs
            df_details = pd.DataFrame(self.results)
            df_details.to_excel(writer, sheet_name='Backup Costs', index=False)

            # Sheet 3: Metadata
            metadata = {
                'Field': ['Report Generated', 'Region', 'Currency', 'Total VMs'],
                'Value': [
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    self.region,
                    self.currency,
                    str(summary['total_vms'])
                ]
            }
            df_metadata = pd.DataFrame(metadata)
            df_metadata.to_excel(writer, sheet_name='Metadata', index=False)

        print(f"\n✓ Excel report generated: {output_path}")
        return output_path


if __name__ == "__main__":
    # Test the calculator
    print("=== Testing Azure Backup Calculator ===\n")

    # Initialize calculator
    calculator = AzureBackupCalculator(
        storage_csv_path="output/storage_mapping_results.csv",
        region="eastus",
        currency="USD"
    )

    # Load data
    if calculator.load_data():
        # Calculate costs (using default retention policies)
        results = calculator.calculate_backup_costs()

        if results['success']:
            summary = results['summary']
            print("\n" + "="*60)
            print("BACKUP COST SUMMARY")
            print("="*60)
            print(f"Total VMs: {summary['total_vms']}")
            print(f"  - HANA VMs: {summary['hana_vms']}")
            print(f"  - Standard VMs: {summary['standard_vms']}")
            print(f"\nTotal Monthly Cost: ${summary['total_monthly_cost']:,.2f} {summary['currency']}")
            print(f"  - HANA: ${summary['hana_monthly_cost']:,.2f}")
            print(f"  - Standard: ${summary['standard_monthly_cost']:,.2f}")
            print(f"\nTotal Annual Cost: ${summary['total_annual_cost']:,.2f} {summary['currency']}")
            print(f"\nTotal Backup Storage: {summary['total_backup_storage_gb']:,.2f} GB")
            print(f"Total Snapshot Storage: {summary['total_snapshot_storage_gb']:,.2f} GB")
            print("="*60)

            # Export results
            calculator.export_to_csv()
            calculator.generate_excel_report()
        else:
            print(f"ERROR: {results['error']}")
    else:
        print("Failed to load data. Make sure Storage CSV exists in output/ directory.")
