"""
Azure Backup Cost Calculator - Standalone Streamlit UI

Reads VM and Storage mapping results and calculates Azure Backup costs independently.
Does NOT modify any existing code - completely standalone module.
"""

import streamlit as st
import pandas as pd
import os
from pathlib import Path
import plotly.express as px
import plotly.graph_objects as go

from backup_calculator import AzureBackupCalculator

# Page config
st.set_page_config(
    page_title="Azure Backup Cost Calculator",
    page_icon="💾",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Title
st.title("💾 Azure Backup Cost Calculator")
st.markdown("Calculate Azure Backup costs based on Storage mapping results")

# Sidebar configuration
with st.sidebar:
    st.header("⚙️ Configuration")

    # Region
    azure_regions = [
        "eastus", "eastus2", "westus", "westus2", "centralus",
        "northeurope", "westeurope", "japaneast", "japanwest",
        "southeastasia", "eastasia", "australiaeast"
    ]
    region = st.selectbox("Azure Region", azure_regions, index=0)

    # Currency
    currency = st.selectbox("Currency", ["USD", "EUR", "GBP", "INR"], index=0)

    st.divider()

    # Backup Policy Configuration
    st.header("📋 Backup Retention Policies")

    st.markdown("**Configure retention policies for backup calculations:**")
    st.info("💡 Both HANA and Standard VMs use the same retention policy")

    # Daily retention
    daily_retention_days = st.number_input(
        "Daily Backups Retention (days)",
        min_value=1,
        max_value=365,
        value=7,
        help="Number of days to retain daily backups"
    )

    # Weekly retention
    weekly_retention_weeks = st.number_input(
        "Weekly Backups Retention (weeks)",
        min_value=0,
        max_value=52,
        value=2,
        help="Number of weeks to retain weekly backups"
    )

    # Monthly retention
    monthly_retention_months = st.number_input(
        "Monthly Backups Retention (months)",
        min_value=0,
        max_value=120,
        value=1,
        help="Number of months to retain monthly backups"
    )

    # Yearly retention
    yearly_retention_years = st.number_input(
        "Yearly Backups Retention (years)",
        min_value=0,
        max_value=99,
        value=1,
        help="Number of years to retain yearly backups"
    )

    # Log retention (for HANA only)
    log_retention_days = st.number_input(
        "Log Backups Retention (days) - HANA Only",
        min_value=1,
        max_value=35,
        value=7,
        help="Number of days to retain log backups (only applicable to HANA VMs)"
    )

    # Build retention policy dict
    retention_policy = {
        'daily_retention_days': daily_retention_days,
        'weekly_retention_weeks': weekly_retention_weeks,
        'monthly_retention_months': monthly_retention_months,
        'yearly_retention_years': yearly_retention_years,
        'log_retention_days': log_retention_days
    }

    st.divider()

    # Non-HANA DB Configuration (Oracle, SQL Server, ASE)
    st.header("🗄️ Non-HANA DB Configuration")

    st.markdown("**Configure backup settings for Non-HANA databases (Oracle, SQL Server, ASE):**")

    # Compression ratio
    compression = st.slider(
        "Database Compression Ratio",
        min_value=0.0,
        max_value=1.0,
        value=0.5,
        step=0.1,
        help="Compression ratio for SQL disk backups (0.5 = 50% compression)"
    )

    # Disk backup days
    disk_backup_days = st.number_input(
        "Disk Backup Days",
        min_value=1,
        max_value=7,
        value=1,
        help="Number of days for disk backup retention"
    )

    # Non-HANA retention settings
    col1, col2, col3 = st.columns(3)
    with col1:
        nh_daily_days = st.number_input(
            "Daily Retention (days)",
            min_value=1,
            max_value=365,
            value=7,
            help="Number of days for daily backup retention in Blob storage"
        )
    with col2:
        nh_weekly_weeks = st.number_input(
            "Weekly Retention (weeks)",
            min_value=1,
            max_value=52,
            value=2,
            help="Number of weeks for weekly full backup retention in Blob storage"
        )
    with col3:
        nh_monthly_months = st.number_input(
            "Monthly Retention (months)",
            min_value=1,
            max_value=120,
            value=3,
            help="Number of months for monthly backup retention in Blob storage"
        )

    # Disk configuration
    st.markdown("**Disk Configuration (GB):**")
    col1, col2, col3 = st.columns(3)
    with col1:
        os_disk_gb = st.number_input(
            "OS Disk",
            min_value=32,
            max_value=512,
            value=64,
            help="OS disk size in GB"
        )
    with col2:
        swap_fs_gb = st.number_input(
            "SWAP FS",
            min_value=32,
            max_value=512,
            value=64,
            help="SWAP file system size in GB"
        )
    with col3:
        usr_sap_gb = st.number_input(
            "USR/SAP",
            min_value=64,
            max_value=1024,
            value=128,
            help="USR/SAP directory size in GB"
        )

    # Build Non-HANA config dict
    non_hana_config = {
        'compression': compression,
        'disk_backup_days': disk_backup_days,
        'daily_retention_days': nh_daily_days,
        'weekly_retention_weeks': nh_weekly_weeks,
        'monthly_retention_months': nh_monthly_months,
        'os_disk_gb': os_disk_gb,
        'swap_fs_gb': swap_fs_gb,
        'usr_sap_gb': usr_sap_gb
    }

# Main content
st.header("📂 Input File")

# Storage mapping CSV path (contains all required data)
storage_csv_path = st.text_input(
    "Storage Mapping CSV Path",
    value="output/storage_mapping_results.csv",
    help="Path to storage mapping results CSV (contains VM, RAM, and Storage data)"
)

if os.path.exists(storage_csv_path):
    st.success(f"✓ File found: {os.path.basename(storage_csv_path)}")
    storage_df = pd.read_csv(storage_csv_path)

    # Show stats
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Total Rows", len(storage_df))
    with col2:
        non_zero = len(storage_df[storage_df['quantity'] > 0])
        st.metric("Rows with Qty > 0", non_zero)
    with col3:
        zero_qty = len(storage_df[storage_df['quantity'] == 0])
        st.metric("Rows with Qty = 0", zero_qty)

    st.info("💡 All rows will be processed. Rows with quantity = 0 will have $0 cost.")
else:
    st.error(f"❌ File not found: {storage_csv_path}")

# Calculate button
st.divider()

if st.button("🚀 Calculate Backup Costs", type="primary", use_container_width=True):
    # Check if file exists
    if not os.path.exists(storage_csv_path):
        st.error("❌ Storage mapping file not found. Please run Storage mapping first.")
    else:
        with st.spinner("Calculating Azure Backup costs..."):
            try:
                # Initialize calculator
                calculator = AzureBackupCalculator(
                    storage_csv_path=storage_csv_path,
                    region=region,
                    currency=currency
                )

                # Load data
                if calculator.load_data():
                    # Calculate costs (using configured retention policies and Non-HANA config)
                    results = calculator.calculate_backup_costs(retention_policy, non_hana_config)

                    if results['success']:
                        # Store in session state
                        st.session_state['backup_results'] = results
                        st.session_state['calculator'] = calculator
                        st.session_state['retention_policy'] = retention_policy
                        st.session_state['non_hana_config'] = non_hana_config

                        st.success("✅ Backup costs calculated successfully!")
                        st.balloons()
                    else:
                        st.error(f"❌ Error: {results.get('error', 'Unknown error')}")
                else:
                    st.error("❌ Failed to load input data")

            except Exception as e:
                st.error(f"❌ Error calculating backup costs: {str(e)}")
                st.exception(e)

# Display results
if 'backup_results' in st.session_state:
    results = st.session_state['backup_results']
    summary = results['summary']
    details = results['details']

    st.divider()
    st.header("📊 Backup Cost Results")

    # Create tabs
    tab1, tab2, tab3, tab4 = st.tabs(["💰 Summary", "📋 Details", "📈 Analytics", "📥 Export"])

    # TAB 1: Summary
    with tab1:
        st.subheader("Backup Cost Summary")

        # Key metrics
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.metric(
                "Total VMs",
                f"{summary['total_vms']}"
            )
            st.caption(f"HANA: {summary['hana_vms']}, Non-HANA DB: {summary['non_hana_db_vms']}, App Server: {summary['standard_vms']}")

        with col2:
            st.metric(
                "Monthly Cost",
                f"${summary['total_monthly_cost']:,.2f}"
            )

        with col3:
            st.metric(
                "Annual Cost",
                f"${summary['total_annual_cost']:,.2f}"
            )

        with col4:
            st.metric(
                "Backup Storage",
                f"{summary['total_backup_storage_gb']:,.0f} GB"
            )

        st.divider()

        # Cost breakdown
        col1, col2 = st.columns(2)

        with col1:
            st.subheader("Cost by VM Type")

            breakdown_df = pd.DataFrame({
                'VM Type': ['HANA', 'Non-HANA DB', 'App Server'],
                'Monthly Cost': [
                    summary['hana_monthly_cost'],
                    summary['non_hana_db_monthly_cost'],
                    summary['standard_monthly_cost']
                ]
            })

            fig = px.pie(
                breakdown_df,
                values='Monthly Cost',
                names='VM Type',
                title='Monthly Cost Distribution',
                hole=0.4
            )
            st.plotly_chart(fig, use_container_width=True)

        with col2:
            st.subheader("Storage Breakdown")

            storage_df = pd.DataFrame({
                'Type': ['Backup Storage', 'Snapshot Storage'],
                'Size (GB)': [
                    summary['total_backup_storage_gb'],
                    summary['total_snapshot_storage_gb']
                ]
            })

            fig = px.bar(
                storage_df,
                x='Type',
                y='Size (GB)',
                title='Storage Utilization',
                text='Size (GB)'
            )
            fig.update_traces(texttemplate='%{text:,.0f} GB', textposition='outside')
            st.plotly_chart(fig, use_container_width=True)

    # TAB 2: Details
    with tab2:
        st.subheader("Detailed Backup Costs")

        # Convert to DataFrame
        df_details = pd.DataFrame(details)

        # Format columns
        df_display = df_details.copy()

        # Format currency columns
        currency_cols = ['protected_instance_cost', 'backup_storage_cost', 'snapshot_cost',
                        'unit_monthly_cost', 'total_monthly_cost']
        for col in currency_cols:
            if col in df_display.columns:
                df_display[col] = df_display[col].apply(lambda x: f"${x:,.2f}")

        # Format GB columns
        gb_cols = ['backup_storage_gb', 'snapshot_storage_gb']
        for col in gb_cols:
            if col in df_display.columns:
                df_display[col] = df_display[col].apply(lambda x: f"{x:,.2f}")

        # Display table
        st.dataframe(df_display, use_container_width=True, hide_index=True)

        # Summary stats
        st.divider()
        col1, col2, col3 = st.columns(3)

        with col1:
            avg_cost = df_details['unit_monthly_cost'].mean()
            st.metric("Average Cost/VM", f"${avg_cost:,.2f}")

        with col2:
            max_cost = df_details['total_monthly_cost'].max()
            st.metric("Highest Cost", f"${max_cost:,.2f}")

        with col3:
            total_storage = df_details['backup_storage_gb'].sum()
            st.metric("Total Storage", f"{total_storage:,.0f} GB")

    # TAB 3: Analytics
    with tab3:
        st.subheader("Cost Analytics")

        df_details = pd.DataFrame(details)

        # Cost by VM chart
        fig = px.bar(
            df_details,
            x='vm_name',
            y='total_monthly_cost',
            color='vm_type',
            title='Monthly Cost by VM',
            labels={'total_monthly_cost': 'Monthly Cost (USD)', 'vm_name': 'VM Name'},
            text='total_monthly_cost'
        )
        fig.update_traces(texttemplate='$%{text:,.0f}', textposition='outside')
        fig.update_layout(xaxis_tickangle=-45)
        st.plotly_chart(fig, use_container_width=True)

        # Cost breakdown by component
        st.divider()
        st.subheader("Cost Component Breakdown")

        # Aggregate costs by component
        total_protected_instance = df_details['protected_instance_cost'].sum() * df_details['quantity'].sum()
        total_backup_storage = df_details['backup_storage_cost'].sum() * df_details['quantity'].sum()
        total_snapshot = df_details['snapshot_cost'].sum() * df_details['quantity'].sum()

        component_df = pd.DataFrame({
            'Component': ['Protected Instance', 'Backup Storage', 'Snapshots'],
            'Cost': [total_protected_instance, total_backup_storage, total_snapshot]
        })

        fig = px.bar(
            component_df,
            x='Component',
            y='Cost',
            title='Cost by Component',
            text='Cost'
        )
        fig.update_traces(texttemplate='$%{text:,.2f}', textposition='outside')
        st.plotly_chart(fig, use_container_width=True)

    # TAB 4: Export
    with tab4:
        st.subheader("Export Results")

        calculator = st.session_state['calculator']

        col1, col2 = st.columns(2)

        with col1:
            st.markdown("### 📄 CSV Export")
            if st.button("Generate CSV", type="secondary", use_container_width=True):
                csv_path = calculator.export_to_csv()
                st.success(f"✓ CSV exported to: {csv_path}")

                # Download button
                if os.path.exists(csv_path):
                    with open(csv_path, 'rb') as f:
                        st.download_button(
                            label="📥 Download CSV",
                            data=f,
                            file_name=os.path.basename(csv_path),
                            mime="text/csv",
                            use_container_width=True
                        )

        with col2:
            st.markdown("### 📊 Excel Report")
            if st.button("Generate Excel Report", type="secondary", use_container_width=True):
                excel_path = calculator.generate_excel_report()
                st.success(f"✓ Excel report generated: {excel_path}")

                # Download button
                if os.path.exists(excel_path):
                    with open(excel_path, 'rb') as f:
                        st.download_button(
                            label="📥 Download Excel",
                            data=f,
                            file_name=os.path.basename(excel_path),
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            use_container_width=True
                        )

        st.divider()

        # Configuration summary
        st.markdown("### ⚙️ Retention Policies Used")

        # Get retention policy from session state
        used_policy = st.session_state.get('retention_policy', retention_policy)

        st.markdown("**Applied Retention Policy:**")
        policy_data = {
            'Setting': ['Daily', 'Weekly', 'Monthly', 'Yearly', 'Log (HANA Only)'],
            'Retention': [
                f"{used_policy['daily_retention_days']} days",
                f"{used_policy['weekly_retention_weeks']} weeks",
                f"{used_policy['monthly_retention_months']} months",
                f"{used_policy['yearly_retention_years']} years",
                f"{used_policy['log_retention_days']} days"
            ]
        }
        st.table(pd.DataFrame(policy_data))

        st.info("💡 This retention policy is applied to both HANA and App Server VMs (log retention only applies to HANA)")

        # Non-HANA DB configuration
        used_nh_config = st.session_state.get('non_hana_config', non_hana_config)

        st.markdown("**Non-HANA DB Configuration:**")
        nh_config_data = {
            'Parameter': [
                'Compression',
                'Disk Backup Days',
                'Daily Retention',
                'Weekly Retention',
                'Monthly Retention',
                'OS Disk',
                'SWAP FS',
                'USR/SAP'
            ],
            'Value': [
                f"{used_nh_config['compression']*100:.0f}%",
                f"{used_nh_config['disk_backup_days']} days",
                f"{used_nh_config['daily_retention_days']} days",
                f"{used_nh_config['weekly_retention_weeks']} weeks",
                f"{used_nh_config['monthly_retention_months']} months",
                f"{used_nh_config['os_disk_gb']} GB",
                f"{used_nh_config['swap_fs_gb']} GB",
                f"{used_nh_config['usr_sap_gb']} GB"
            ]
        }
        st.table(pd.DataFrame(nh_config_data))

        st.info("💡 This configuration is applied to Non-HANA DB VMs (Oracle, SQL Server, ASE)")

# Footer
st.divider()
st.markdown("""
<div style='text-align: center; color: #666;'>
    <p>Azure Backup Cost Calculator | Independent Module | Reads from Storage mapping results</p>
</div>
""", unsafe_allow_html=True)
