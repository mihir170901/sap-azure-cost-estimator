"""
Excel Export Module for SAP to Azure Migration Cost Estimator
Generates consolidated Excel output with multiple sheets
"""

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.utils.dataframe import dataframe_to_rows
from datetime import datetime
import io


class MigrationCostExporter:
    """Export migration cost analysis to formatted Excel"""

    def __init__(self, results, contract_duration, currency_symbol="$", currency_code="USD", ri_optimization=None):
        """
        Initialize exporter with results data

        Args:
            results: Dictionary containing all analysis results
            contract_duration: Dict with years and months
            currency_symbol: Currency symbol for formatting (e.g., "$", "€", "£")
            currency_code: Currency code (e.g., "USD", "EUR", "GBP")
            ri_optimization: Optional RI optimization result for calculating effective costs
        """
        self.results = results
        self.contract_duration = contract_duration
        self.currency_symbol = currency_symbol
        self.currency_code = currency_code
        self.ri_optimization = ri_optimization

        # Calculate total months
        self.total_months = (contract_duration.get('years', 0) * 12 +
                            contract_duration.get('months', 0))

        # Define styling
        self.header_fill = PatternFill(start_color="0078D4", end_color="0078D4", fill_type="solid")
        self.header_font = Font(bold=True, color="FFFFFF", size=11)
        self.total_fill = PatternFill(start_color="FFC000", end_color="FFC000", fill_type="solid")
        self.total_font = Font(bold=True, size=11)
        self.border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )

    def get_effective_monthly_cost(self, module_costs, optimal_strategy):
        """
        Calculate effective monthly cost based on optimal RI mix

        Args:
            module_costs: Dict with keys 'total_monthly_cost_payg', 'total_monthly_cost_ri_1y', 'total_monthly_cost_ri_3y'
            optimal_strategy: Dict from RI optimization['optimal']

        Returns:
            float: Effective monthly cost based on optimal RI mix
        """
        if self.total_months == 0:
            return 0

        payg = module_costs.get('total_monthly_cost_payg', 0)
        ri_1y = module_costs.get('total_monthly_cost_ri_1y', 0)
        ri_3y = module_costs.get('total_monthly_cost_ri_3y', 0)

        # Calculate total cost based on optimal RI mix
        total_cost = (
            (optimal_strategy.get('ri_3y', 0) * 36 * ri_3y) +
            (optimal_strategy.get('ri_1y', 0) * 12 * ri_1y) +
            (optimal_strategy.get('payg_months', 0) * payg)
        )

        # Return effective monthly cost
        return total_cost / self.total_months

    def create_consolidated_totals_sheet(self, ws):
        """Create the consolidated totals sheet with fixed format"""
        ws.title = "consolidated_totals"

        # Set column widths
        ws.column_dimensions['A'].width = 25
        ws.column_dimensions['B'].width = 18
        ws.column_dimensions['C'].width = 28
        ws.column_dimensions['D'].width = 22
        ws.column_dimensions['E'].width = 25

        # Header row
        headers = ['Module', 'Monthly Cost', f'Contract Duration ({self.total_months} months)',
                   'Contract Total Cost', 'Notes']
        ws.append(headers)

        # Style header
        for col in range(1, 6):
            cell = ws.cell(row=1, column=col)
            cell.fill = self.header_fill
            cell.font = self.header_font
            cell.border = self.border
            cell.alignment = Alignment(horizontal='center', vertical='center')

        # Extract costs using optimal RI strategy
        if self.ri_optimization and self.total_months > 0:
            # Calculate effective monthly costs based on optimal RI mix
            vm_monthly = self.get_effective_monthly_cost(
                self.results['vm_cost_summary'],
                self.ri_optimization['optimal']
            )
            storage_monthly = self.get_effective_monthly_cost(
                self.results['storage_cost_summary'],
                self.ri_optimization['optimal']
            )
            optimal_label = self.ri_optimization['optimal']['breakdown']
        else:
            # Fallback to 3Y RI if no optimization available
            vm_monthly = self.results['vm_cost_summary']['total_monthly_cost_ri_3y']
            storage_monthly = self.results['storage_cost_summary']['total_monthly_cost_ri_3y']
            optimal_label = '3Y RI Optimized'

        backup_summary = self.results.get('backup_summary', {})
        backup_monthly = backup_summary.get('total_monthly_cost', 0)
        network_results = self.results.get('network_results', {})
        network_monthly = network_results.get('total_monthly_cost', 0)

        # Data rows
        data = [
            ['VM Costs', vm_monthly, self.total_months, vm_monthly * self.total_months, optimal_label],
            ['Storage Costs', storage_monthly, self.total_months, storage_monthly * self.total_months, optimal_label],
            ['Network Costs', network_monthly, self.total_months, network_monthly * self.total_months, 'PAYG Only'],
            ['Backup Costs', backup_monthly, self.total_months, backup_monthly * self.total_months, 'PAYG Only'],
        ]

        # Add data rows
        for row_data in data:
            ws.append(row_data)

        # Add total row
        total_monthly = vm_monthly + storage_monthly + network_monthly + backup_monthly
        total_contract = total_monthly * self.total_months
        ws.append(['TOTAL', total_monthly, self.total_months, total_contract, ''])

        # Format data rows (rows 2-5)
        for row in range(2, 6):
            for col in range(1, 6):
                cell = ws.cell(row=row, column=col)
                cell.border = self.border
                cell.alignment = Alignment(horizontal='left' if col == 1 or col == 5 else 'right',
                                          vertical='center')

                # Format currency columns
                if col in [2, 4]:
                    cell.number_format = f'{self.currency_symbol}#,##0.00'
                elif col == 3:
                    cell.number_format = '0'

        # Format total row (row 6)
        for col in range(1, 6):
            cell = ws.cell(row=6, column=col)
            cell.fill = self.total_fill
            cell.font = self.total_font
            cell.border = self.border
            cell.alignment = Alignment(horizontal='left' if col == 1 or col == 5 else 'right',
                                      vertical='center')
            if col in [2, 4]:
                cell.number_format = f'{self.currency_symbol}#,##0.00'
            elif col == 3:
                cell.number_format = '0'

        # Add metadata section
        ws.append([])  # Empty row
        ws.append(['Analysis Metadata'])
        ws.cell(row=8, column=1).font = Font(bold=True, size=11)

        metadata = [
            ['Analysis Date', datetime.now().strftime('%Y-%m-%d %H:%M:%S')],
            ['Contract Duration', f"{self.contract_duration.get('years', 0)} years {self.contract_duration.get('months', 0)} months"],
            ['Total VMs', self.results['vm_cost_summary']['total_vms']],
            ['VMs with Pricing', self.results['vm_cost_summary']['vms_with_pricing']],
            ['Currency', f"{self.currency_code} ({self.currency_symbol})"],
        ]

        for item in metadata:
            ws.append(item)

        # Style metadata
        for row in range(9, 14):
            ws.cell(row=row, column=1).font = Font(bold=True)
            ws.cell(row=row, column=1).alignment = Alignment(horizontal='left')
            ws.cell(row=row, column=2).alignment = Alignment(horizontal='left')

    def create_vm_details_sheet(self, ws):
        """Create VM details sheet"""
        ws.title = "vm_details"

        # Get VM results DataFrame - export ALL columns
        vm_df = self.results['vm_results'].copy()

        # Use all columns from the dataframe
        vm_export = vm_df

        # Get column names to identify cost columns
        col_names = list(vm_export.columns)
        cost_col_indices = [i+1 for i, col in enumerate(col_names)
                           if 'cost' in col.lower() or 'price' in col.lower()]

        # Write to worksheet
        for r_idx, row in enumerate(dataframe_to_rows(vm_export, index=False, header=True), 1):
            for c_idx, value in enumerate(row, 1):
                cell = ws.cell(row=r_idx, column=c_idx, value=value)
                cell.border = self.border

                # Header row
                if r_idx == 1:
                    cell.fill = self.header_fill
                    cell.font = self.header_font
                    cell.alignment = Alignment(horizontal='center', vertical='center')
                else:
                    # Format currency columns (any column with 'cost' or 'price' in name)
                    if c_idx in cost_col_indices:
                        try:
                            cell.number_format = f'{self.currency_symbol}#,##0.00'
                            cell.alignment = Alignment(horizontal='right')
                        except:
                            cell.alignment = Alignment(horizontal='left')
                    else:
                        cell.alignment = Alignment(horizontal='left')

        # Auto-fit columns
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column].width = adjusted_width

    def create_storage_details_sheet(self, ws):
        """Create storage details sheet"""
        ws.title = "storage_details"

        # Get storage results DataFrame - export ALL columns
        storage_df = self.results['storage_results'].copy()

        # Use all columns from the dataframe
        storage_export = storage_df

        # Get column names to identify cost columns
        col_names = list(storage_export.columns)
        cost_col_indices = [i+1 for i, col in enumerate(col_names)
                           if 'cost' in col.lower() or 'price' in col.lower()]

        # Write to worksheet
        for r_idx, row in enumerate(dataframe_to_rows(storage_export, index=False, header=True), 1):
            for c_idx, value in enumerate(row, 1):
                cell = ws.cell(row=r_idx, column=c_idx, value=value)
                cell.border = self.border

                if r_idx == 1:
                    cell.fill = self.header_fill
                    cell.font = self.header_font
                    cell.alignment = Alignment(horizontal='center', vertical='center')
                else:
                    # Format currency columns (any column with 'cost' or 'price' in name)
                    if c_idx in cost_col_indices:
                        try:
                            cell.number_format = f'{self.currency_symbol}#,##0.00'
                            cell.alignment = Alignment(horizontal='right')
                        except:
                            cell.alignment = Alignment(horizontal='left')
                    else:
                        cell.alignment = Alignment(horizontal='left')

        # Auto-fit columns
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column].width = adjusted_width

    def create_network_details_sheet(self, ws):
        """Create network details sheet"""
        ws.title = "network_details"

        # Get network results
        network_results = self.results.get('network_results', {})
        components = network_results.get('components', [])

        if components:
            network_df = pd.DataFrame(components)

            # Use all columns from the dataframe
            network_export = network_df

            # Get column names to identify cost columns
            col_names = list(network_export.columns)
            cost_col_indices = [i+1 for i, col in enumerate(col_names)
                               if 'cost' in col.lower() or 'price' in col.lower()]

            # Write to worksheet
            for r_idx, row in enumerate(dataframe_to_rows(network_export, index=False, header=True), 1):
                for c_idx, value in enumerate(row, 1):
                    cell = ws.cell(row=r_idx, column=c_idx, value=value)
                    cell.border = self.border

                    if r_idx == 1:
                        cell.fill = self.header_fill
                        cell.font = self.header_font
                        cell.alignment = Alignment(horizontal='center', vertical='center')
                    else:
                        # Format currency columns (any column with 'cost' or 'price' in name)
                        if c_idx in cost_col_indices:
                            try:
                                cell.number_format = f'{self.currency_symbol}#,##0.00'
                                cell.alignment = Alignment(horizontal='right')
                            except:
                                cell.alignment = Alignment(horizontal='left')
                        else:
                            cell.alignment = Alignment(horizontal='left')
        else:
            # No network components
            ws.append(['No network components configured'])

        # Auto-fit columns
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column].width = adjusted_width

    def create_backup_details_sheet(self, ws):
        """Create backup details sheet"""
        ws.title = "backup_details"

        # Get backup results
        backup_summary = self.results.get('backup_summary', {})
        backup_details = backup_summary.get('backup_details', [])

        if backup_details:
            backup_df = pd.DataFrame(backup_details)

            # Drop columns that contain complex objects (dictionaries, lists)
            # These can't be directly exported to Excel
            columns_to_drop = []
            for col in backup_df.columns:
                # Check first non-null value in the column
                sample_val = backup_df[col].dropna().iloc[0] if not backup_df[col].dropna().empty else None
                if isinstance(sample_val, (dict, list)):
                    columns_to_drop.append(col)

            backup_export = backup_df.drop(columns=columns_to_drop, errors='ignore')

            # Get column names to identify cost columns
            col_names = list(backup_export.columns)
            cost_col_indices = [i+1 for i, col in enumerate(col_names)
                               if 'cost' in col.lower() or 'price' in col.lower()]

            # Write to worksheet
            for r_idx, row in enumerate(dataframe_to_rows(backup_export, index=False, header=True), 1):
                for c_idx, value in enumerate(row, 1):
                    # Convert any remaining complex objects to string
                    if isinstance(value, (dict, list)):
                        value = str(value)

                    cell = ws.cell(row=r_idx, column=c_idx, value=value)
                    cell.border = self.border

                    if r_idx == 1:
                        cell.fill = self.header_fill
                        cell.font = self.header_font
                        cell.alignment = Alignment(horizontal='center', vertical='center')
                    else:
                        # Format currency columns (any column with 'cost' or 'price' in name)
                        if c_idx in cost_col_indices:
                            try:
                                cell.number_format = f'{self.currency_symbol}#,##0.00'
                                cell.alignment = Alignment(horizontal='right')
                            except:
                                cell.alignment = Alignment(horizontal='left')
                        else:
                            cell.alignment = Alignment(horizontal='left')
        else:
            # No backup data
            ws.append(['No backup data available'])

        # Auto-fit columns
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column].width = adjusted_width

    def generate_excel(self):
        """Generate complete Excel file with all sheets"""
        wb = Workbook()
        wb.remove(wb.active)  # Remove default sheet

        # Create all sheets
        ws1 = wb.create_sheet("consolidated_totals")
        self.create_consolidated_totals_sheet(ws1)

        ws2 = wb.create_sheet("vm_details")
        self.create_vm_details_sheet(ws2)

        ws3 = wb.create_sheet("storage_details")
        self.create_storage_details_sheet(ws3)

        ws4 = wb.create_sheet("network_details")
        self.create_network_details_sheet(ws4)

        ws5 = wb.create_sheet("backup_details")
        self.create_backup_details_sheet(ws5)

        # Save to BytesIO
        excel_buffer = io.BytesIO()
        wb.save(excel_buffer)
        excel_buffer.seek(0)

        return excel_buffer.getvalue()
