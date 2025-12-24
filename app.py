"""
SAP to Azure Migration Cost Estimator
AI-powered infrastructure analysis and cost estimation
"""

import streamlit as st
import pandas as pd
import sys
import os
import plotly.express as px
import plotly.graph_objects as go
from dotenv import load_dotenv
from pathlib import Path
import io
from datetime import datetime
import unicodedata
import re
import tempfile

# Load environment variables
load_dotenv()

# Import local modules
from ai_extractor import AIInfrastructureExtractor
import vm_mapper
import storage_mapper
from backup_calculator import AzureBackupCalculator
from network_estimator_direct import NetworkCostEstimatorDirect
from excel_exporter import MigrationCostExporter


# Utility Functions
def normalize_vm_name(name: str) -> str:
    """
    Normalize VM name by removing unicode artifacts and standardizing format

    This fixes data flow issues between modules caused by zero-width unicode characters
    (U+200B, U+FEFF, etc.) in VM names from Excel/BOM files.

    Steps:
    1. Remove zero-width characters (U+200B, U+FEFF, etc.)
    2. Normalize unicode (NFC form)
    3. Trim whitespace
    4. Collapse multiple spaces

    Args:
        name: Original VM name (may contain unicode artifacts)

    Returns:
        Normalized VM name for consistent lookups across modules
    """
    if not name or not isinstance(name, str):
        return name

    # Remove zero-width characters (zero-width space, zero-width joiner, BOM, etc.)
    name = re.sub(r'[\u200b\u200c\u200d\ufeff]', '', name)

    # Normalize unicode to NFC form (canonical composition)
    name = unicodedata.normalize('NFC', name)

    # Trim leading/trailing whitespace and collapse multiple spaces
    name = ' '.join(name.split())

    return name


def calculate_total_production_hana_ram(vm_results_df):
    """
    Calculate total RAM from production environment HANA database servers
    Uses VM mapping results which has Azure VM RAM and database type

    Args:
        vm_results_df: DataFrame from VM mapping with columns:
                      row_id, vm_name, environment, database_type, ram_gb, quantity, etc.

    Returns:
        float: Total Azure VM RAM in GB from production HANA DB servers
    """
    if vm_results_df is None or len(vm_results_df) == 0:
        print("[DEBUG] calculate_total_production_hana_ram: No data provided (empty DataFrame)")
        return 0.0

    try:
        print("\n" + "="*80)
        print("[DEBUG] PRIVATE LINK - PRODUCTION HANA RAM CALCULATION")
        print("="*80)
        print(f"Total VMs in VM mapping results: {len(vm_results_df)}")

        # Filter for production environment HANA databases
        # Environment can be: Production, Prod, PRD (case insensitive)
        # Database can be: HANA, SAP HANA, etc. (case insensitive)
        prod_hana = vm_results_df[
            (vm_results_df['environment'].str.lower().str.contains('prod|prd', na=False)) &
            (vm_results_df['database_type'].str.lower().str.contains('hana', na=False))
        ]

        print(f"\n[DEBUG] Production HANA VMs found: {len(prod_hana)}")
        print(f"[DEBUG] Filter criteria: environment contains 'prod' OR 'prd' AND database_type contains 'hana' (case insensitive)")

        if len(prod_hana) == 0:
            print("\n[WARNING] No Production HANA DB servers found in VM mapping results")
            print("Criteria: environment contains 'prod' or 'prd' AND database_type contains 'hana' (case insensitive)")

            # Show all HANA VMs for debugging (any environment)
            all_hana = vm_results_df[
                vm_results_df['database_type'].str.lower().str.contains('hana', na=False)
            ]
            if len(all_hana) > 0:
                print(f"\n[DEBUG] Found {len(all_hana)} HANA VMs in total (all environments):")
                print("-" * 120)
                print(f"{'Row ID':<8} {'VM Name':<30} {'Environment':<20} {'Database':<20} {'Azure RAM (GB)':<15}")
                print("-" * 120)
                for idx, row in all_hana.iterrows():
                    vm_name = str(row.get('vm_name', 'N/A'))[:29]
                    environment = str(row.get('environment', 'N/A'))[:19]
                    database = str(row.get('database_type', 'N/A'))[:19]
                    ram = float(row['ram_gb']) if pd.notna(row.get('ram_gb')) else 0.0
                    row_id = int(row.get('row_id', -1)) if pd.notna(row.get('row_id')) else -1
                    print(f"{row_id:<8} {vm_name:<30} {environment:<20} {database:<20} {ram:<15.2f}")
                print("-" * 120)

            print("="*80 + "\n")
            return 0.0

        # Sum up Azure VM RAM * quantity for each Production HANA VM
        total_ram = 0.0
        print("\nDetailed breakdown of Production HANA servers:")
        print("-" * 120)
        print(f"{'Row ID':<8} {'VM Name':<30} {'Environment':<20} {'Database':<20} {'Azure RAM (GB)':<15} {'Qty':<6} {'Total (GB)':<12}")
        print("-" * 120)

        for idx, row in prod_hana.iterrows():
            ram = float(row['ram_gb']) if pd.notna(row['ram_gb']) else 0.0
            quantity = float(row['quantity']) if pd.notna(row['quantity']) else 1.0
            contribution = ram * quantity
            total_ram += contribution

            vm_name = str(row.get('vm_name', 'N/A'))[:29]
            environment = str(row.get('environment', 'N/A'))[:19]
            database = str(row.get('database_type', 'N/A'))[:19]
            row_id = int(row.get('row_id', -1)) if pd.notna(row.get('row_id')) else -1

            print(f"{row_id:<8} {vm_name:<30} {environment:<20} {database:<20} {ram:<15.2f} {quantity:<6.0f} {contribution:<12.2f}")

        print("-" * 120)
        print(f"{'TOTAL PRODUCTION HANA RAM (Azure VM RAM):':<105} {total_ram:.2f} GB")
        print("="*80 + "\n")

        return total_ram

    except Exception as e:
        print(f"[ERROR] Error calculating production HANA RAM: {e}")
        import traceback
        traceback.print_exc()
        return 0.0


def calculate_private_link_outbound_data(total_prod_hana_ram_gb, num_users, usage_per_user_mb, active_period_percent):
    """
    Calculate Private Link outbound data in GB

    Formula: (((num_users * usage_per_user_mb * active_period * 8 * 22) / 1024) / 1024) + total_prod_hana_ram_gb

    Where:
    - num_users: Total number of users
    - usage_per_user_mb: Data usage per user per hour in MB
    - active_period_percent: Percentage of time users are active (0-100)
    - 8: Hours per day
    - 22: Working days per month
    - /1024 /1024: Convert MB to GB
    - total_prod_hana_ram_gb: Total RAM from production HANA DB servers

    Args:
        total_prod_hana_ram_gb: Total RAM in GB from production HANA servers
        num_users: Number of users
        usage_per_user_mb: Usage per user per hour in MB
        active_period_percent: Active period percentage (0-100)

    Returns:
        float: Total outbound data in GB
    """
    try:
        print("\n" + "="*80)
        print("[DEBUG] PRIVATE LINK - OUTBOUND DATA CALCULATION")
        print("="*80)
        print("Input Parameters:")
        print(f"  - Number of Users: {num_users}")
        print(f"  - Usage per User per Hour: {usage_per_user_mb} MB")
        print(f"  - Active Period: {active_period_percent}%")
        print(f"  - Production HANA RAM: {total_prod_hana_ram_gb:.2f} GB")

        # Convert percentage to decimal (70% -> 0.7)
        active_period = active_period_percent / 100.0
        print(f"\nActive Period (decimal): {active_period}")

        # Calculate user activity data in GB - step by step
        step1 = num_users * usage_per_user_mb * active_period * 8 * 22
        print(f"\nFormula Breakdown:")
        print(f"  Step 1: {num_users} users × {usage_per_user_mb} MB × {active_period} × 8 hrs × 22 days")
        print(f"         = {step1:.2f} MB")

        step2 = step1 / 1024
        print(f"  Step 2: {step1:.2f} MB ÷ 1024 = {step2:.2f} MB (convert to MB proper)")

        user_data_gb = step2 / 1024
        print(f"  Step 3: {step2:.2f} MB ÷ 1024 = {user_data_gb:.2f} GB (convert to GB)")

        print(f"\nUser Activity Data: {user_data_gb:.2f} GB")
        print(f"Production HANA RAM: {total_prod_hana_ram_gb:.2f} GB")

        # Add production HANA RAM
        total_outbound_gb = user_data_gb + total_prod_hana_ram_gb

        print("-" * 80)
        print(f"TOTAL PRIVATE LINK OUTBOUND DATA: {total_outbound_gb:.2f} GB ({total_outbound_gb/1024:.4f} TB)")
        print("="*80 + "\n")

        return round(total_outbound_gb, 2)

    except Exception as e:
        print(f"[ERROR] Error calculating Private Link outbound data: {e}")
        import traceback
        traceback.print_exc()
        return 5898.24  # Return default value on error


# Page config
st.set_page_config(
    page_title="SAP to Azure Cost Estimator",
    page_icon="☁️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS
st.markdown("""
<style>
    .stTabs [data-baseweb="tab-list"] {
        gap: 24px;
    }
    .stTabs [data-baseweb="tab"] {
        height: 50px;
        padding-left: 20px;
        padding-right: 20px;
    }
</style>
""", unsafe_allow_html=True)

# Helper function for default network components
def get_default_network_components():
    """Return default network components list with all service types"""
    return [
        {
            'component_name': 'Private Link',
            'service_type': 'Private Link',
            'region': 'primary',
            'quantity': 1,
            'private_endpoints': 10,
            'hours': 730,
            'outbound_data_gb': 5898.24,
            'inbound_data_gb': 100.0
        },
        {
            'component_name': 'IP Addresses',
            'service_type': 'Public IP',
            'region': 'primary',
            'quantity': 1,
            'sku_tier': 'Standard',
            'static_ip_count': 10,
            'ip_prefix_count': 10,
            'hours': 730
        },
        {
            'component_name': 'VNet Peering',
            'service_type': 'VNet Peering',
            'region': 'primary',
            'quantity': 1,
            'source_region': 'eastus',
            'destination_region': 'westus',
            'data_gb': 1000.0
        },
        {
            'component_name': 'Bandwidth',
            'service_type': 'Bandwidth',
            'region': 'primary',
            'quantity': 1,
            'data_transfer_gb': 5000.0,
            'routing_preference': 'MGN'
        },
        {
            'component_name': 'Application Gateway',
            'service_type': 'Application Gateway',
            'region': 'primary',
            'quantity': 1,
            'sku_tier': 'WAF_V2',
            'compute_units': 2,
            'persistent_connections': 1000,
            'throughput_mbps': 1.0,
            'data_transfer_gb': 1000.0,
            'hours': 730
        },
        {
            'component_name': 'VPN Gateway',
            'service_type': 'VPN Gateway',
            'region': 'primary',
            'quantity': 1,
            'sku_tier': 'VpnGw2AZ',
            'hours': 730
        },
        {
            'component_name': 'Azure Firewall',
            'service_type': 'Azure Firewall',
            'region': 'primary',
            'quantity': 1,
            'sku_tier': 'Standard',
            'hours': 730,
            'data_processed_tb': 5.0
        },
        {
            'component_name': 'Load Balancer',
            'service_type': 'Load Balancer',
            'region': 'primary',
            'quantity': 1,
            'sku_tier': 'Standard',
            'rules': 20,
            'data_gb': 1000.0,
            'hours': 730
        },
        {
            'component_name': 'Key Vault',
            'service_type': 'Key Vault',
            'region': 'primary',
            'quantity': 1,
            'hsm_keys': 100,
            'renewals': 50
        },
        {
            'component_name': 'Azure Monitor',
            'service_type': 'Azure Monitor',
            'region': 'primary',
            'quantity': 1,
            'vm_count': 88,
            'basic_log_mb': 100.0,
            'analytics_log_mb': 10.0,
            'app_insights_gb': 2.0
        },
        {
            'component_name': 'Defender for Cloud',
            'service_type': 'Defender for Cloud',
            'region': 'primary',
            'quantity': 1,
            'vm_count': 22,
            'plan_type': 'P1'
        },
        {
            'component_name': 'Azure Files',
            'service_type': 'Azure Files',
            'region': 'primary',
            'quantity': 1,
            'storage_gb': 5000.0,
            'tier': 'Premium',
            'redundancy': 'ZRS'
        },
        {
            'component_name': 'Front Door',
            'service_type': 'Front Door',
            'region': 'primary',
            'quantity': 1,
            'sku_tier': 'Standard',
            'zone': '1',
            'outbound_gb': 1000.0,
            'inbound_gb': 500.0
        }
    ]

# Azure regions list
AZURE_REGIONS = [
    "eastus", "eastus2", "westus", "westus2", "westus3",
    "centralus", "northcentralus", "southcentralus", "westcentralus",
    "canadacentral", "canadaeast",
    "brazilsouth",
    "northeurope", "westeurope",
    "uksouth", "ukwest",
    "francecentral", "francesouth",
    "germanywestcentral",
    "norwayeast", "norwaywest",
    "switzerlandnorth", "switzerlandwest",
    "swedencentral",
    "eastasia", "southeastasia",
    "japaneast", "japanwest",
    "australiaeast", "australiasoutheast",
    "centralindia", "southindia", "westindia",
    "koreacentral", "koreasouth",
    "uaenorth", "uaecentral",
    "southafricanorth", "southafricawest"
]

# Service type list for network components
service_types = [
    "VPN Gateway",
    "Application Gateway",
    "Azure Firewall",
    "Load Balancer",
    "Bandwidth",
    "VNet Peering",
    "Private Link",
    "Public IP",
    "Key Vault",
    "Azure Monitor",
    "Defender for Cloud",
    "Azure Files",
    "Front Door"
]

# Initialize session state
if 'results' not in st.session_state:
    st.session_state.results = None

if 'network_components' not in st.session_state:
    st.session_state.network_components = get_default_network_components()

if 'network_results' not in st.session_state:
    st.session_state.network_results = None

# Header
st.title("☁️ SAP to Azure Migration Cost Estimator")
st.markdown("AI-powered infrastructure analysis and cost estimation for SAP to Azure migrations")

# Sidebar - Configuration
with st.sidebar:
    st.header("⚙️ Configuration")

    # Azure Configuration
    st.subheader("Azure Settings")

    region = st.selectbox(
        "Primary Region",
        AZURE_REGIONS,
        help="Azure region for pricing (used for all non-DR environments)"
    )

    secondary_region = st.selectbox(
        "Secondary Region (DR)",
        AZURE_REGIONS + ["None"],
        help="Azure region for Disaster Recovery environments (VMs with DR/Disaster Recovery environment)"
    )

    # Handle "None" selection
    if secondary_region == "None":
        secondary_region = None

    currency = st.selectbox(
        "Currency",
        ["USD", "EUR", "GBP", "INR", "CAD", "AUD"],
        help="Currency for all cost estimates"
    )

    st.divider()

    # Contract Duration
    st.subheader("Contract Duration")

    col1, col2 = st.columns(2)
    with col1:
        contract_years = st.number_input(
            "Years",
            min_value=0,
            max_value=10,
            value=3,
            step=1,
            help="Contract duration in years"
        )
    with col2:
        contract_months = st.number_input(
            "Months",
            min_value=0,
            max_value=11,
            value=0,
            step=1,
            help="Additional months (0-11)"
        )

    total_contract_months = contract_years * 12 + contract_months
    st.caption(f"Total: {contract_years} year(s) {contract_months} month(s) = {total_contract_months} months")

    st.divider()

    # Storage Configuration
    st.subheader("Storage Settings")

    growth_factor = st.slider(
        "Storage Growth Factor",
        min_value=1.0,
        max_value=2.0,
        value=1.1,
        step=0.1,
        help="Growth factor for non-HANA database storage (10% = 1.1x)"
    )

    st.divider()

    # Backup Configuration
    st.subheader("Backup Settings")

    with st.expander("HANA & Standard VM Retention", expanded=False):
        col1, col2 = st.columns(2)
        with col1:
            daily_retention_days = st.number_input("Daily Retention (days)", 1, 365, 7, key="daily_retention")
            weekly_retention_weeks = st.number_input("Weekly Retention (weeks)", 1, 52, 2, key="weekly_retention")
        with col2:
            monthly_retention_months = st.number_input("Monthly Retention (months)", 1, 120, 1, key="monthly_retention")
            yearly_retention_years = st.number_input("Yearly Retention (years)", 1, 10, 1, key="yearly_retention")

        log_retention_days = st.number_input("Log Backup Retention (days) - HANA only", 1, 35, 7, key="log_retention")

    with st.expander("Non-HANA DB Configuration", expanded=False):
        nh_compression = st.slider("Database Compression Ratio", 0.0, 1.0, 0.5, 0.1, key="nh_compression")
        nh_disk_backup_days = st.number_input("Disk Backup Days", 1, 7, 1, key="nh_disk_backup")

        col1, col2, col3 = st.columns(3)
        with col1:
            nh_daily_days = st.number_input("Daily (days)", 1, 365, 7, key="nh_daily")
        with col2:
            nh_weekly_weeks = st.number_input("Weekly (weeks)", 1, 52, 2, key="nh_weekly")
        with col3:
            nh_monthly_months = st.number_input("Monthly (months)", 1, 120, 3, key="nh_monthly")

        col1, col2, col3 = st.columns(3)
        with col1:
            nh_os_disk_gb = st.number_input("OS Disk (GB)", 32, 512, 64, key="nh_os_disk")
        with col2:
            nh_swap_fs_gb = st.number_input("SWAP FS (GB)", 32, 512, 64, key="nh_swap_fs")
        with col3:
            nh_usr_sap_gb = st.number_input("USR/SAP (GB)", 64, 1024, 128, key="nh_usr_sap")

    st.divider()

    # Network Configuration
    st.subheader("Network Configs")

    pl_num_users = st.number_input(
        "Number of Users",
        min_value=1,
        max_value=10000,
        value=200,
        step=10,
        help="Total number of users accessing the system (used for Private Link outbound data calculation)",
        key="pl_num_users"
    )

    # Hidden defaults for Private Link calculation
    pl_usage_per_user_mb = 5.0  # Default: 5 MB per user per hour
    pl_active_period = 70  # Default: 70% active period

    st.divider()

# Network margin set to 0 (no markup on network costs)
margin_percentage = 0

# Get Azure OpenAI credentials from Streamlit secrets or environment variables
# Supports both Streamlit Cloud (secrets.toml) and local development (.env)
try:
    # Try Streamlit secrets first (for Streamlit Cloud deployment)
    azure_openai_key = st.secrets.get("AZURE_OPENAI_API_KEY", "")
    azure_openai_endpoint = st.secrets.get("AZURE_OPENAI_ENDPOINT", "")
    azure_openai_deployment = st.secrets.get("AZURE_OPENAI_DEPLOYMENT", "")
    azure_openai_api_version = st.secrets.get("AZURE_OPENAI_API_VERSION", "2024-08-01-preview")
except (FileNotFoundError, KeyError, AttributeError):
    # Fallback to environment variables (for local development)
    azure_openai_key = os.getenv("AZURE_OPENAI_API_KEY", "")
    azure_openai_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT", "")
    azure_openai_deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT", "")
    azure_openai_api_version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-08-01-preview")

# Validate all required Azure OpenAI credentials
missing_creds = []
if not azure_openai_key:
    missing_creds.append("AZURE_OPENAI_API_KEY")
if not azure_openai_endpoint:
    missing_creds.append("AZURE_OPENAI_ENDPOINT")
if not azure_openai_deployment:
    missing_creds.append("AZURE_OPENAI_DEPLOYMENT")

if missing_creds:
    st.error(f"❌ Missing Azure OpenAI credentials: {', '.join(missing_creds)}")
    st.info("💡 For local development, set these in your `.env` file:")
    for cred in missing_creds:
        st.code(f"{cred}=<your-value>")
    st.info("💡 For Streamlit Cloud, add these to your app's secrets in the dashboard.")
    st.stop()

# File uploader - Main section
st.header("📁 Upload Excel Bill of Materials")
uploaded_file = st.file_uploader(
    "Upload your SAP infrastructure Excel file (BOM)",
    type=['xlsx', 'xls'],
    help="Upload your SAP infrastructure Excel file"
)

st.divider()

# Main content area - Network Configuration
st.header("🌐 Network Infrastructure Configuration")
st.markdown("Configure your network components. These will be used to calculate network costs in the analysis.")

# Initialize editing state if not exists
if 'editing_network_index' not in st.session_state:
    st.session_state.editing_network_index = None

# Initialize expander state (closed initially, but stays open after user interacts)
if 'network_expander_expanded' not in st.session_state:
    st.session_state.network_expander_expanded = False

# Collapsible section for network components
with st.expander(f"📋 Network Components ({len(st.session_state.network_components)}) - Click to Expand/Collapse", expanded=st.session_state.network_expander_expanded):
    if st.session_state.network_components:
        for i, comp in enumerate(st.session_state.network_components):
            service_type = comp.get('service_type', 'Unknown')

            # Check if this component is being edited
            if st.session_state.editing_network_index == i:
                # Show edit form
                st.markdown(f"### Editing: {comp['component_name']}")

                with st.form(key=f"edit_network_form_{i}"):
                    # Common fields
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        edit_name = st.text_input("Component Name", value=comp.get('component_name', ''))
                    with col2:
                        region_options = ["primary", "secondary"] + AZURE_REGIONS
                        current_region = comp.get('region', 'primary')
                        region_idx = region_options.index(current_region) if current_region in region_options else 0
                        edit_region = st.selectbox("Region", region_options, index=region_idx)
                    with col3:
                        edit_quantity = st.number_input("Quantity", min_value=1, max_value=100, value=int(comp.get('quantity', 1)))

                    # Service-specific fields
                    edit_data = {
                        'component_name': edit_name,
                        'service_type': service_type,
                        'region': edit_region,
                        'quantity': edit_quantity
                    }

                    # Add service-specific fields based on type (same logic as before but cleaner)
                    if service_type == 'Private Link':
                        col1, col2 = st.columns(2)
                        with col1:
                            edit_data['private_endpoints'] = st.number_input("Private Endpoints", min_value=1, max_value=1000, value=int(comp.get('private_endpoints', 10)))
                            edit_data['hours'] = st.number_input("Hours/Month", min_value=1, max_value=744, value=int(comp.get('hours', 730)))
                        with col2:
                            edit_data['outbound_data_gb'] = st.number_input("Outbound Data (GB)", min_value=0.0, max_value=100000.0, value=float(comp.get('outbound_data_gb', 0)))
                            edit_data['inbound_data_gb'] = st.number_input("Inbound Data (GB)", min_value=0.0, max_value=100000.0, value=float(comp.get('inbound_data_gb', 0)))

                    elif service_type == 'VPN Gateway':
                        col1, col2 = st.columns(2)
                        with col1:
                            sku_options = ["VpnGw1", "VpnGw1AZ", "VpnGw2", "VpnGw2AZ", "VpnGw3", "VpnGw3AZ", "VpnGw4", "VpnGw4AZ", "VpnGw5", "VpnGw5AZ"]
                            current_sku = comp.get('sku_tier', 'VpnGw2AZ')
                            sku_idx = sku_options.index(current_sku) if current_sku in sku_options else 3
                            edit_data['sku_tier'] = st.selectbox("SKU", sku_options, index=sku_idx)
                        with col2:
                            edit_data['hours'] = st.number_input("Hours/Month", min_value=1, max_value=744, value=int(comp.get('hours', 730)))

                    elif service_type == 'Application Gateway':
                        col1, col2 = st.columns(2)
                        with col1:
                            tier_options = ["WAF_V2", "Standard_V2"]
                            current_tier = comp.get('sku_tier', 'WAF_V2')
                            tier_idx = tier_options.index(current_tier) if current_tier in tier_options else 0
                            edit_data['sku_tier'] = st.selectbox("Tier", tier_options, index=tier_idx)
                            edit_data['compute_units'] = st.number_input("Compute Units", min_value=1, max_value=125, value=int(comp.get('compute_units', 2)))
                            edit_data['persistent_connections'] = st.number_input("Persistent Connections", min_value=0, max_value=100000, value=int(comp.get('persistent_connections', 1000)))
                        with col2:
                            edit_data['throughput_mbps'] = st.number_input("Throughput (Mbps)", min_value=0.0, max_value=1000.0, value=float(comp.get('throughput_mbps', 1)))
                            edit_data['data_transfer_gb'] = st.number_input("Data Transfer (GB)", min_value=0.0, max_value=100000.0, value=float(comp.get('data_transfer_gb', 0)))
                            edit_data['hours'] = st.number_input("Hours/Month", min_value=1, max_value=744, value=int(comp.get('hours', 730)))

                    # Add remaining service types with minimal code
                    elif service_type in ['Azure Firewall', 'Load Balancer', 'Bandwidth', 'VNet Peering',
                                         'Public IP', 'Key Vault', 'Azure Monitor', 'Defender for Cloud',
                                         'Azure Files', 'Front Door']:
                        # Copy all existing parameters
                        for key, value in comp.items():
                            if key not in ['component_name', 'service_type', 'region', 'quantity']:
                                edit_data[key] = value
                        st.info(f"Editing {service_type} - All parameters preserved. To modify specific fields, use the detailed form below.")

                    # Form buttons
                    col1, col2 = st.columns(2)
                    with col1:
                        if st.form_submit_button("Save", type="primary", use_container_width=True):
                            st.session_state.network_components[i] = edit_data
                            st.session_state.editing_network_index = None
                            st.session_state.network_expander_expanded = True
                            st.rerun()
                    with col2:
                        if st.form_submit_button("Cancel", use_container_width=True):
                            st.session_state.editing_network_index = None
                            st.session_state.network_expander_expanded = True
                            st.rerun()

                st.divider()

            else:
                # Show normal view (card-based)
                col1, col2, col3 = st.columns([4, 1, 1])

                with col1:
                    st.markdown(f"**{i+1}. {comp['component_name']}** ({service_type})")

                    # Build parameter string
                    params = [f"Region: {comp['region']}", f"Qty: {comp['quantity']}"]

                    # Add service-specific params
                    if service_type == 'VPN Gateway':
                        params.extend([f"SKU: {comp.get('sku_tier', 'N/A')}", f"Hours: {comp.get('hours', 730)}"])
                    elif service_type == 'Application Gateway':
                        params.extend([f"Tier: {comp.get('sku_tier', 'N/A')}", f"CU: {comp.get('compute_units', 2)}",
                                      f"Connections: {comp.get('persistent_connections', 1000)}", f"Throughput: {comp.get('throughput_mbps', 1)} Mbps",
                                      f"Data: {comp.get('data_transfer_gb', 0)} GB"])
                    elif service_type == 'Azure Firewall':
                        params.extend([f"Tier: {comp.get('sku_tier', 'N/A')}", f"Hours: {comp.get('hours', 730)}",
                                      f"Data: {comp.get('data_processed_tb', 0)} TB"])
                    elif service_type == 'Load Balancer':
                        params.extend([f"SKU: {comp.get('sku_tier', 'N/A')}", f"Rules: {comp.get('rules', 0)}",
                                      f"Data: {comp.get('data_gb', 0)} GB"])
                    elif service_type == 'Bandwidth':
                        params.extend([f"Data: {comp.get('data_transfer_gb', 0)} GB",
                                      f"Routing: {comp.get('routing_preference', 'MGN')}"])
                    elif service_type == 'VNet Peering':
                        params.extend([f"Source: {comp.get('source_region', 'N/A')}", f"Dest: {comp.get('destination_region', 'N/A')}",
                                      f"Data: {comp.get('data_gb', 0)} GB"])
                    elif service_type == 'Private Link':
                        params.extend([f"Endpoints: {comp.get('private_endpoints', 1)}", f"Hours: {comp.get('hours', 730)}",
                                      f"Out: {comp.get('outbound_data_gb', 0)} GB", f"In: {comp.get('inbound_data_gb', 0)} GB"])
                    elif service_type == 'Public IP':
                        params.extend([f"Type: {comp.get('sku_tier', 'N/A')}", f"Static IPs: {comp.get('static_ip_count', 0)}",
                                      f"Prefixes: {comp.get('ip_prefix_count', 0)}"])
                    elif service_type == 'Key Vault':
                        params.extend([f"HSM Keys: {comp.get('hsm_keys', 0)}", f"Renewals: {comp.get('renewals', 0)}"])
                    elif service_type == 'Azure Monitor':
                        params.extend([f"VMs: {comp.get('vm_count', 0)}", f"Basic: {comp.get('basic_log_mb', 0)} MB/VM/day",
                                      f"Analytics: {comp.get('analytics_log_mb', 0)} MB/VM/day", f"App Insights: {comp.get('app_insights_gb', 0)} GB/day"])
                    elif service_type == 'Defender for Cloud':
                        params.extend([f"VMs: {comp.get('vm_count', 0)}", f"Plan: {comp.get('plan_type', 'P1')}"])
                    elif service_type == 'Azure Files':
                        params.extend([f"Storage: {comp.get('storage_gb', 0)} GB", f"Tier: {comp.get('tier', 'Premium')}",
                                      f"Redundancy: {comp.get('redundancy', 'ZRS')}"])
                    elif service_type == 'Front Door':
                        params.extend([f"Tier: {comp.get('sku_tier', 'N/A')}", f"Zone: {comp.get('zone', '1')}",
                                      f"Out: {comp.get('outbound_gb', 0)} GB", f"In: {comp.get('inbound_gb', 0)} GB"])

                    st.caption(" | ".join(params))

                with col2:
                    if st.button("Edit", key=f"edit_net_{i}"):
                        st.session_state.editing_network_index = i
                        st.session_state.network_expander_expanded = True
                        st.rerun()

                with col3:
                    if st.button("Remove", key=f"remove_net_{i}"):
                        st.session_state.network_components.pop(i)
                        st.session_state.network_expander_expanded = True
                        st.rerun()

        # Management buttons after components
        st.divider()
        col1, col2 = st.columns(2)
        with col1:
            if st.button("🔄 Reset to Defaults", use_container_width=True):
                st.session_state.network_components = get_default_network_components()
                st.session_state.editing_network_index = None
                st.session_state.network_expander_expanded = True
                st.rerun()
        with col2:
            if st.button("🗑️ Clear All", use_container_width=True):
                st.session_state.network_components = []
                st.session_state.editing_network_index = None
                st.session_state.network_expander_expanded = True
                st.rerun()

    else:
        st.info("No components added yet. Use the form below to add network components.")

    # Add New Network Component Form (inside expander)
    st.divider()
    st.subheader("➕ Add Additional Network Components")
    st.caption("Use this form to add more network service instances to your configuration.")

    selected_service = st.selectbox("Select Service Type", service_types, key="add_service_selector")

    # Dynamic form based on service type
    with st.form(key="add_component_form"):
        st.subheader(f"Add {selected_service}")

        # Common fields
        col1, col2, col3 = st.columns(3)

        with col1:
            component_name = st.text_input(
                "Component Name",
                value=f"{selected_service}",
                help="Descriptive name for this component"
            )

        with col2:
            region_choice = st.selectbox(
                "Region",
                ["primary", "secondary"] + AZURE_REGIONS,
                help="Select region or use primary/secondary"
            )

        with col3:
            quantity = st.number_input(
                "Quantity",
                min_value=1,
                max_value=100,
                value=1,
                help="Number of instances"
            )

        st.divider()

        # Service-specific fields
        component_data = {
            'component_name': component_name,
            'service_type': selected_service,
            'region': region_choice,
            'quantity': quantity
        }

        if selected_service == "VPN Gateway":
            col1, col2 = st.columns(2)
            with col1:
                sku = st.selectbox(
                    "SKU",
                    ["VpnGw1", "VpnGw1AZ", "VpnGw2", "VpnGw2AZ", "VpnGw3", "VpnGw3AZ", "VpnGw4", "VpnGw4AZ", "VpnGw5", "VpnGw5AZ"],
                    index=3,
                    help="VPN Gateway SKU"
                )
            with col2:
                hours = st.number_input("Hours/Month", min_value=1, max_value=744, value=730)
    
            component_data['sku_tier'] = sku
            component_data['hours'] = hours
    
        elif selected_service == "Application Gateway":
            col1, col2 = st.columns(2)
            with col1:
                tier = st.selectbox("Tier", ["WAF_V2", "Standard_V2"], help="Application Gateway tier")
                compute_units = st.number_input("Compute Units", min_value=1, max_value=125, value=2)
                persistent_connections = st.number_input("Persistent Connections", min_value=0, max_value=100000, value=1000)
            with col2:
                throughput_mbps = st.number_input("Throughput (Mbps)", min_value=0.0, max_value=1000.0, value=1.0)
                data_transfer_gb = st.number_input("Data Transfer (GB)", min_value=0.0, max_value=100000.0, value=0.0)
                hours = st.number_input("Hours/Month", min_value=1, max_value=744, value=730)
    
            component_data['sku_tier'] = tier
            component_data['compute_units'] = compute_units
            component_data['persistent_connections'] = persistent_connections
            component_data['throughput_mbps'] = throughput_mbps
            component_data['data_transfer_gb'] = data_transfer_gb
            component_data['hours'] = hours
    
        elif selected_service == "Azure Firewall":
            col1, col2 = st.columns(2)
            with col1:
                tier = st.selectbox("Tier", ["Standard", "Premium", "Basic"])
                hours = st.number_input("Hours/Month", min_value=1, max_value=744, value=730)
            with col2:
                data_processed_tb = st.number_input("Data Processed (TB)", min_value=0.0, max_value=1000.0, value=0.0)
    
            component_data['sku_tier'] = tier
            component_data['hours'] = hours
            component_data['data_processed_tb'] = data_processed_tb
    
        elif selected_service == "Load Balancer":
            col1, col2 = st.columns(2)
            with col1:
                sku = st.selectbox("SKU", ["Standard", "Basic"])
                rules = st.number_input("Rules Count", min_value=0, max_value=1000, value=5)
            with col2:
                data_gb = st.number_input("Data Processed (GB)", min_value=0.0, max_value=100000.0, value=0.0)
                hours = st.number_input("Hours/Month", min_value=1, max_value=744, value=730)
    
            component_data['sku_tier'] = sku
            component_data['rules'] = rules
            component_data['data_gb'] = data_gb
            component_data['hours'] = hours
    
        elif selected_service == "Bandwidth":
            col1, col2 = st.columns(2)
            with col1:
                data_transfer_gb = st.number_input("Data Transfer (GB)", min_value=0.0, max_value=1000000.0, value=1000.0)
            with col2:
                routing_preference = st.selectbox("Routing Preference", ["MGN", "Internet"])
    
            component_data['data_transfer_gb'] = data_transfer_gb
            component_data['routing_preference'] = routing_preference
    
        elif selected_service == "VNet Peering":
            col1, col2 = st.columns(2)
            with col1:
                source_region = st.selectbox("Source Region", AZURE_REGIONS, key="vnet_source")
                data_gb = st.number_input("Data Transfer (GB)", min_value=0.0, max_value=100000.0, value=100.0)
            with col2:
                destination_region = st.selectbox("Destination Region", AZURE_REGIONS, key="vnet_dest")
    
            component_data['source_region'] = source_region
            component_data['destination_region'] = destination_region
            component_data['data_gb'] = data_gb
    
        elif selected_service == "Private Link":
            col1, col2 = st.columns(2)
            with col1:
                private_endpoints = st.number_input("Private Endpoints", min_value=1, max_value=1000, value=1)
                hours = st.number_input("Hours/Month", min_value=1, max_value=744, value=730)
            with col2:
                outbound_data_gb = st.number_input("Outbound Data (GB)", min_value=0.0, max_value=100000.0, value=0.0)
                inbound_data_gb = st.number_input("Inbound Data (GB)", min_value=0.0, max_value=100000.0, value=0.0)
    
            component_data['private_endpoints'] = private_endpoints
            component_data['hours'] = hours
            component_data['outbound_data_gb'] = outbound_data_gb
            component_data['inbound_data_gb'] = inbound_data_gb
    
        elif selected_service == "Public IP":
            col1, col2 = st.columns(2)
            with col1:
                ip_type = st.selectbox("IP Type", ["Standard", "Basic", "Global"])
                static_ip_count = st.number_input("Static IP Count", min_value=0, max_value=1000, value=1)
            with col2:
                ip_prefix_count = st.number_input("IP Prefix Count", min_value=0, max_value=100, value=0)
                hours = st.number_input("Hours/Month", min_value=1, max_value=744, value=730)
    
            component_data['sku_tier'] = ip_type
            component_data['static_ip_count'] = static_ip_count
            component_data['ip_prefix_count'] = ip_prefix_count
            component_data['hours'] = hours
    
        elif selected_service == "Key Vault":
            col1, col2 = st.columns(2)
            with col1:
                hsm_keys = st.number_input("HSM Protected Keys", min_value=0, max_value=10000, value=0)
            with col2:
                renewals = st.number_input("Certificate Renewals", min_value=0, max_value=10000, value=0)
    
            component_data['hsm_keys'] = hsm_keys
            component_data['renewals'] = renewals
    
        elif selected_service == "Azure Monitor":
            col1, col2 = st.columns(2)
            with col1:
                vm_count = st.number_input("VM Count", min_value=1, max_value=10000, value=88)
                basic_log_mb = st.number_input("Basic Log (MB/VM/Day)", min_value=0.0, max_value=10000.0, value=100.0)
                analytics_log_mb = st.number_input("Analytics Log (MB/VM/Day)", min_value=0.0, max_value=10000.0, value=10.0)
            with col2:
                app_insights_gb = st.number_input("App Insights (GB/Day)", min_value=0.0, max_value=1000.0, value=2.0)
    
            component_data['vm_count'] = vm_count
            component_data['basic_log_mb'] = basic_log_mb
            component_data['analytics_log_mb'] = analytics_log_mb
            component_data['app_insights_gb'] = app_insights_gb
    
        elif selected_service == "Defender for Cloud":
            col1, col2 = st.columns(2)
            with col1:
                vm_count = st.number_input("VM Count", min_value=1, max_value=10000, value=88)
            with col2:
                plan_type = st.selectbox("Plan Type", ["CSPM", "P1", "P2"], index=1)
    
            component_data['vm_count'] = vm_count
            component_data['plan_type'] = plan_type
    
        elif selected_service == "Azure Files":
            col1, col2 = st.columns(2)
            with col1:
                storage_gb = st.number_input("Storage (GB)", min_value=0.0, max_value=100000.0, value=100.0)
                tier = st.selectbox("Tier", ["Premium", "Standard"])
            with col2:
                redundancy = st.selectbox("Redundancy", ["LRS", "ZRS", "GRS"])
    
            component_data['storage_gb'] = storage_gb
            component_data['tier'] = tier
            component_data['redundancy'] = redundancy
    
        elif selected_service == "Front Door":
            col1, col2 = st.columns(2)
            with col1:
                tier = st.selectbox("Tier", ["Standard", "Premium"])
                zone = st.selectbox("Zone", ["1", "2", "3", "4", "5"], help="1: NA/EU, 2: Asia, 3: SA, 4: AU, 5: India")
            with col2:
                outbound_gb = st.number_input("Outbound Data (GB)", min_value=0.0, max_value=100000.0, value=0.0)
                inbound_gb = st.number_input("Inbound Data (GB)", min_value=0.0, max_value=100000.0, value=0.0)
    
            component_data['sku_tier'] = tier
            component_data['zone'] = zone
            component_data['outbound_gb'] = outbound_gb
            component_data['inbound_gb'] = inbound_gb
    
        # Submit button
        submitted = st.form_submit_button("➕ Add Component", type="primary", use_container_width=True)

        if submitted:
            st.session_state.network_components.append(component_data)
            st.session_state.network_expander_expanded = True
            st.success(f"✅ Added: {component_name}")
            st.rerun()

st.divider()

if uploaded_file:
    st.success(f"✅ Uploaded: {uploaded_file.name}")

    # Process button
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        process_button = st.button(
            "🚀 Analyze & Estimate Costs",
            type="primary",
            use_container_width=True
        )

    if process_button:
        # Setup paths
        work_dir = Path(__file__).parent
        data_dir = work_dir / "data"

        # Create temporary directory for processing files
        # This ensures unique file paths for concurrent users
        temp_dir = tempfile.mkdtemp(prefix="azure_cost_")

        # Debug: Show where files are being stored
        st.info(f"📁 Processing files in temporary directory: `{temp_dir}`")

        try:
            # Temporary file paths (unique per user session)
            temp_excel = os.path.join(temp_dir, "temp_upload.xlsx")
            extracted_csv = os.path.join(temp_dir, "extracted_infrastructure.csv")
            vm_results_csv = os.path.join(temp_dir, "vm_mapping_results.csv")
            storage_results_csv = os.path.join(temp_dir, "storage_mapping_results.csv")

            # Data file paths (using local data directory - these are read-only resources)
            azure_skus_json = str(data_dir / "sap_certified_vms.json")
            licensing_json = str(data_dir / "os_licensing_costs.json")
            storage_config_json = str(data_dir / "storage_mapping_config.json")

            # Save uploaded file
            with open(temp_excel, "wb") as f:
                f.write(uploaded_file.getbuffer())

            # Progress tracking
            progress_bar = st.progress(0)
            status_text = st.empty()
            # STEP 1: AI Extraction
            status_text.text("Step 1/3: Extracting data with AI...")
            progress_bar.progress(0.1)

            # Capture print output
            output_capture = io.StringIO()
            sys.stdout = output_capture

            extractor = AIInfrastructureExtractor(
                api_key=azure_openai_key,
                endpoint=azure_openai_endpoint,
                deployment=azure_openai_deployment,
                api_version=azure_openai_api_version
            )
            extracted_df = extractor.extract(temp_excel, extracted_csv)

            sys.stdout = sys.__stdout__

            if extracted_df is None or len(extracted_df) == 0:
                st.error("❌ Failed to extract data from Excel")
                st.stop()

            # CRITICAL: Add row_id as the PRIMARY KEY for matching across modules
            # This fixes issues with duplicate/missing vm_names in BOMs
            extracted_df.insert(0, 'row_id', range(len(extracted_df)))

            # CRITICAL: Normalize VM names to remove unicode artifacts (zero-width spaces, etc.)
            # This ensures consistent name matching across VM, Storage, and Backup modules
            if 'vm_name' in extracted_df.columns:
                extracted_df['vm_name'] = extracted_df['vm_name'].apply(normalize_vm_name)

            # Re-save the normalized data with row_id to extracted_csv for downstream modules
            extracted_df.to_csv(extracted_csv, index=False, encoding='utf-8-sig')
            st.info(f"✓ Added row_id and normalized VM names for {len(extracted_df)} rows")

            progress_bar.progress(0.3)
            st.success(f"✅ Extracted {len(extracted_df)} VMs")

            # STEP 2: VM Mapping
            status_text.text("Step 2/3: Mapping VMs to Azure SKUs...")
            progress_bar.progress(0.4)

            # Capture print output
            output_capture = io.StringIO()
            sys.stdout = output_capture

            vm_mapper.run(
                input_csv=extracted_csv,
                azure_skus_json=azure_skus_json,
                licensing_json=licensing_json,
                output_csv=vm_results_csv,
                region=region,
                secondary_region=secondary_region,
                currency=currency
            )

            sys.stdout = sys.__stdout__

            vm_results_df = pd.read_csv(vm_results_csv)
            progress_bar.progress(0.6)
            st.success(f"✅ Mapped {len(vm_results_df)} VMs")

            # Calculate and update Private Link outbound data dynamically
            # This must be done AFTER VM mapping to get Azure VM RAM
            total_prod_hana_ram = calculate_total_production_hana_ram(vm_results_df)
            private_link_outbound_gb = calculate_private_link_outbound_data(
                total_prod_hana_ram_gb=total_prod_hana_ram,
                num_users=pl_num_users,
                usage_per_user_mb=pl_usage_per_user_mb,
                active_period_percent=pl_active_period
            )

            # Update the Private Link component in network_components
            for component in st.session_state.network_components:
                if component.get('service_type') == 'Private Link':
                    component['outbound_data_gb'] = private_link_outbound_gb
                    st.info(f"✓ Updated Private Link outbound data: {private_link_outbound_gb:.2f} GB (Production HANA RAM: {total_prod_hana_ram:.2f} GB)")
                    break

            # STEP 3: Storage Mapping
            status_text.text("Step 3/3: Mapping storage configurations...")
            progress_bar.progress(0.7)

            # Capture print output
            output_capture = io.StringIO()
            sys.stdout = output_capture

            storage_mapper.run(
                config_path=storage_config_json,
                input_csv=extracted_csv,
                vm_mapping_csv=vm_results_csv,
                output_csv=storage_results_csv,
                region=region,
                secondary_region=secondary_region,
                currency=currency,
                growth_factor=growth_factor
            )

            sys.stdout = sys.__stdout__

            storage_results_df = pd.read_csv(storage_results_csv)
            progress_bar.progress(0.85)
            st.success(f"✅ Mapped storage for {len(storage_results_df)} VMs")

            # Calculate backup costs
            st.write("Calculating Azure Backup costs...")

            # Prepare retention policy for HANA and Standard VMs
            retention_policy = {
                'daily_retention_days': daily_retention_days,
                'weekly_retention_weeks': weekly_retention_weeks,
                'monthly_retention_months': monthly_retention_months,
                'yearly_retention_years': yearly_retention_years,
                'log_retention_days': log_retention_days
            }

            # Prepare Non-HANA DB configuration
            non_hana_config = {
                'compression': nh_compression,
                'disk_backup_days': nh_disk_backup_days,
                'daily_retention_days': nh_daily_days,
                'weekly_retention_weeks': nh_weekly_weeks,
                'monthly_retention_months': nh_monthly_months,
                'os_disk_gb': nh_os_disk_gb,
                'swap_fs_gb': nh_swap_fs_gb,
                'usr_sap_gb': nh_usr_sap_gb
            }

            # Initialize backup calculator
            backup_calc = AzureBackupCalculator(
                storage_csv_path=storage_results_csv,
                region=region,
                currency=currency
            )

            # Load data and calculate costs
            if backup_calc.load_data():
                backup_results = backup_calc.calculate_backup_costs(
                    retention_policy=retention_policy,
                    non_hana_config=non_hana_config
                )

                if backup_results['success']:
                    backup_summary = backup_results['summary']
                    backup_details = backup_results['details']

                    # Add backup_details to backup_summary for Excel export
                    backup_summary['backup_details'] = backup_details

                    # Convert to DataFrame
                    backup_df = pd.DataFrame(backup_details)

                    progress_bar.progress(0.9)
                    st.success(f"✅ Calculated backup costs for {backup_summary['total_vms']} VMs")
                else:
                    backup_summary = None
                    backup_df = None
                    st.warning(f"⚠️ Backup calculation failed: {backup_results.get('error', 'Unknown error')}")
            else:
                backup_summary = None
                backup_df = None
                st.warning("⚠️ Could not load data for backup calculation")

            # Calculate summaries
            progress_bar.progress(0.95)

            # VM cost summary - aggregate all three pricing tiers
            vms_with_pricing = vm_results_df[vm_results_df['pricing_available'] == 'Yes']

            # Aggregate compute costs for all three tiers (already includes quantity)
            total_compute_cost_payg = vms_with_pricing['total_compute_cost_payg'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()
            total_compute_cost_ri_1y = vms_with_pricing['total_compute_cost_ri_1y'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()
            total_compute_cost_ri_3y = vms_with_pricing['total_compute_cost_ri_3y'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()

            # Licensing cost is the same across all tiers (already includes quantity)
            total_licensing_cost = vms_with_pricing['total_licensing_cost_usd'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()

            # Total VM costs for all three tiers
            total_vm_cost_payg = vms_with_pricing['total_cost_payg'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()
            total_vm_cost_ri_1y = vms_with_pricing['total_cost_ri_1y'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()
            total_vm_cost_ri_3y = vms_with_pricing['total_cost_ri_3y'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()

            # Storage cost summary - aggregate all three pricing tiers
            storage_with_pricing = storage_results_df[storage_results_df['pricing_available'] == 'Yes']

            total_storage_cost_payg = storage_with_pricing['total_monthly_cost_payg'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()
            total_storage_cost_ri_1y = storage_with_pricing['total_monthly_cost_ri_1y'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()
            total_storage_cost_ri_3y = storage_with_pricing['total_monthly_cost_ri_3y'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            ).sum()

            # Get backup monthly cost (backup is PAYG only, no RI pricing)
            total_backup_cost = backup_summary.get('total_monthly_cost', 0) if backup_summary else 0

            # Calculate network costs (network is PAYG only, no RI pricing)
            network_estimator = NetworkCostEstimatorDirect()
            network_results = network_estimator.estimate_costs(
                components=st.session_state.network_components,
                primary_region=region,
                secondary_region=secondary_region if secondary_region else region,
                margin_percentage=margin_percentage
            )
            total_network_cost = network_results['total_monthly_cost']  # Use base cost without margin

            # Store results in session state with all three pricing tiers
            st.session_state.results = {
                'extracted_data': extracted_df,
                'vm_results': vm_results_df,
                'storage_results': storage_results_df,
                'vm_cost_summary': {
                    'total_vms': len(vm_results_df),
                    'vms_with_pricing': len(vms_with_pricing),
                    'vms_without_match': len(vm_results_df[vm_results_df['recommended_sku'] == 'NO_MATCH']),
                    'total_compute_cost_payg': total_compute_cost_payg,
                    'total_compute_cost_ri_1y': total_compute_cost_ri_1y,
                    'total_compute_cost_ri_3y': total_compute_cost_ri_3y,
                    'total_licensing_cost': total_licensing_cost,
                    'total_monthly_cost_payg': total_vm_cost_payg,
                    'total_monthly_cost_ri_1y': total_vm_cost_ri_1y,
                    'total_monthly_cost_ri_3y': total_vm_cost_ri_3y,
                    'total_annual_cost_payg': total_vm_cost_payg * 12,
                    'total_annual_cost_ri_1y': total_vm_cost_ri_1y * 12,
                    'total_annual_cost_ri_3y': total_vm_cost_ri_3y * 12
                },
                'storage_cost_summary': {
                    'total_vms': len(storage_results_df),
                    'hana_vms': len(storage_results_df[storage_results_df['storage_type'] == 'HANA']),
                    'non_hana_db_vms': len(storage_results_df[storage_results_df['storage_type'] == 'NON_HANA_DB']),
                    'app_server_vms': len(storage_results_df[storage_results_df['storage_type'] == 'APP_SERVER']),
                    'vms_with_pricing': len(storage_with_pricing),
                    'total_monthly_cost_payg': total_storage_cost_payg,
                    'total_monthly_cost_ri_1y': total_storage_cost_ri_1y,
                    'total_monthly_cost_ri_3y': total_storage_cost_ri_3y,
                    'total_annual_cost_payg': total_storage_cost_payg * 12,
                    'total_annual_cost_ri_1y': total_storage_cost_ri_1y * 12,
                    'total_annual_cost_ri_3y': total_storage_cost_ri_3y * 12
                },
                'total_cost_summary': {
                    'monthly_costs': {
                        # Backup and Network costs are PAYG only (no RI), added to all tiers
                        'payg': total_vm_cost_payg + total_storage_cost_payg + total_backup_cost + total_network_cost,
                        'ri_1y': total_vm_cost_ri_1y + total_storage_cost_ri_1y + total_backup_cost + total_network_cost,
                        'ri_3y': total_vm_cost_ri_3y + total_storage_cost_ri_3y + total_backup_cost + total_network_cost
                    },
                    'annual_costs': {
                        'payg': (total_vm_cost_payg + total_storage_cost_payg + total_backup_cost + total_network_cost) * 12,
                        'ri_1y': (total_vm_cost_ri_1y + total_storage_cost_ri_1y + total_backup_cost + total_network_cost) * 12,
                        'ri_3y': (total_vm_cost_ri_3y + total_storage_cost_ri_3y + total_backup_cost + total_network_cost) * 12
                    }
                },
                'network_results': network_results,
                'backup_results': backup_df if backup_df is not None else pd.DataFrame(),
                'backup_summary': backup_summary if backup_summary is not None else {},
                'region': region,
                'currency': currency,
                'contract_duration': {
                    'years': contract_years,
                    'months': contract_months,
                    'total_months': total_contract_months
                }
            }

            # Clear progress indicators
            progress_bar.empty()
            status_text.empty()

            st.success("✅ Analysis complete! View results below.")

        except Exception as e:
            sys.stdout = sys.__stdout__  # Restore stdout
            st.error(f"❌ Error: {str(e)}")
            import traceback
            with st.expander("Show error details"):
                st.code(traceback.format_exc())
            st.stop()

        finally:
            # Cleanup temporary directory and all files within it
            # This happens whether processing succeeds or fails
            try:
                import shutil
                if os.path.exists(temp_dir):
                    shutil.rmtree(temp_dir)
            except Exception as cleanup_error:
                # Log cleanup error but don't fail the app
                print(f"Warning: Failed to cleanup temp directory {temp_dir}: {cleanup_error}")
                # Temp files will be cleaned up by OS eventually

# Helper function to get currency symbol
def get_currency_symbol(currency_code):
    """Get currency symbol from currency code"""
    currency_symbols = {
        'USD': '$',
        'EUR': '€',
        'GBP': '£',
        'INR': '₹',
        'CAD': 'CA$',
        'AUD': 'A$'
    }
    return currency_symbols.get(currency_code, '$')


def get_primary_pricing_tier(ri_optimization):
    """
    Get the primary pricing tier column name based on optimal strategy

    Returns the pricing tier that should be used for detailed breakdowns
    (the tier with the most months in the optimal strategy)

    Args:
        ri_optimization: Dict from calculate_optimal_ri_combination()

    Returns:
        str: Column name suffix like 'ri_3y', 'ri_1y', or 'payg'
    """
    if not ri_optimization:
        return 'ri_3y'

    optimal = ri_optimization['optimal']

    # Count months for each tier in the optimal strategy
    months_3y = optimal.get('ri_3y', 0) * 36
    months_1y = optimal.get('ri_1y', 0) * 12
    months_payg = optimal.get('payg_months', 0)

    # Return the tier with the most months
    if months_3y >= months_1y and months_3y >= months_payg:
        return 'ri_3y'
    elif months_1y >= months_payg:
        return 'ri_1y'
    else:
        return 'payg'


def get_effective_monthly_cost(module_costs, optimal_strategy, total_months):
    """
    Calculate effective monthly cost based on optimal RI mix

    Handles all scenarios:
    - 1Y contract: 1x 1Y RI → uses ri_1y pricing
    - 2Y contract: 2x 1Y RI → uses ri_1y pricing
    - 3Y contract: 1x 3Y RI → uses ri_3y pricing
    - 4Y contract: 1x 3Y RI + 1x 1Y RI → blended (36mo @ ri_3y + 12mo @ ri_1y)
    - 6Y contract: 2x 3Y RI → uses ri_3y pricing

    Args:
        module_costs: Dict with keys 'total_monthly_cost_payg', 'total_monthly_cost_ri_1y', 'total_monthly_cost_ri_3y'
        optimal_strategy: Dict from calculate_optimal_ri_combination()['optimal']
        total_months: Total contract duration in months

    Returns:
        float: Effective monthly cost based on optimal RI mix
    """
    if total_months == 0:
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
    return total_cost / total_months


def calculate_optimal_ri_combination(pricing_tiers, total_months):
    """
    Calculate the most cost-effective combination of Reserved Instances using ACTUAL Azure pricing

    Args:
        pricing_tiers: Dict with keys 'payg', 'ri_1y', 'ri_3y' containing actual monthly costs
        total_months: Total contract duration in months

    Returns:
        dict with optimal combination and costs
    """
    # Get actual monthly prices from Azure API (not estimates!)
    payg_monthly = pricing_tiers['payg']
    ri_1y_monthly = pricing_tiers['ri_1y']
    ri_3y_monthly = pricing_tiers['ri_3y']

    # Calculate all possible combinations using ACTUAL prices
    combinations = []

    # Option 1: Maximum 3Y RI coverage
    num_3y = total_months // 36
    remaining_after_3y = total_months % 36
    num_1y_after_3y = remaining_after_3y // 12
    payg_months_option1 = remaining_after_3y % 12

    cost_option1 = (
        (num_3y * 36 * ri_3y_monthly) +        # Use ACTUAL 3Y RI price
        (num_1y_after_3y * 12 * ri_1y_monthly) +  # Use ACTUAL 1Y RI price
        (payg_months_option1 * payg_monthly)      # Use ACTUAL PAYG price
    )

    combinations.append({
        'name': 'Max 3Y RI',
        'ri_3y': num_3y,
        'ri_1y': num_1y_after_3y,
        'payg_months': payg_months_option1,
        'total_cost': cost_option1,
        'breakdown': f"{num_3y}x 3Y RI + {num_1y_after_3y}x 1Y RI + {payg_months_option1}mo PAYG" if num_3y > 0 or num_1y_after_3y > 0 else f"{payg_months_option1}mo Pay-as-you-go"
    })

    # Option 2: Maximum 1Y RI coverage (no 3Y)
    num_1y = total_months // 12
    payg_months_option2 = total_months % 12

    cost_option2 = (
        (num_1y * 12 * ri_1y_monthly) +        # Use ACTUAL 1Y RI price
        (payg_months_option2 * payg_monthly)      # Use ACTUAL PAYG price
    )

    combinations.append({
        'name': 'Max 1Y RI',
        'ri_3y': 0,
        'ri_1y': num_1y,
        'payg_months': payg_months_option2,
        'total_cost': cost_option2,
        'breakdown': f"{num_1y}x 1Y RI + {payg_months_option2}mo PAYG" if num_1y > 0 else f"{payg_months_option2}mo Pay-as-you-go"
    })

    # Option 3: Full Pay-as-you-go
    cost_option3 = total_months * payg_monthly

    combinations.append({
        'name': 'Pay-as-you-go',
        'ri_3y': 0,
        'ri_1y': 0,
        'payg_months': total_months,
        'total_cost': cost_option3,
        'breakdown': f"{total_months}mo Pay-as-you-go"
    })

    # Find the optimal (cheapest) combination
    optimal = min(combinations, key=lambda x: x['total_cost'])

    # Calculate savings compared to full PAYG
    payg_total = cost_option3
    savings = payg_total - optimal['total_cost']
    savings_percentage = (savings / payg_total * 100) if payg_total > 0 else 0

    # Calculate actual discount percentages from ACTUAL Azure prices
    discount_1y = ((payg_monthly - ri_1y_monthly) / payg_monthly * 100) if payg_monthly > 0 else 0
    discount_3y = ((payg_monthly - ri_3y_monthly) / payg_monthly * 100) if payg_monthly > 0 else 0

    return {
        'optimal': optimal,
        'all_combinations': combinations,
        'savings': savings,
        'savings_percentage': savings_percentage,
        'payg_total': payg_total,
        'monthly_payg': payg_monthly,
        'monthly_1y_ri': ri_1y_monthly,
        'monthly_3y_ri': ri_3y_monthly,
        'actual_discount_1y': discount_1y,
        'actual_discount_3y': discount_3y
    }

# Display results
if st.session_state.results:
    results = st.session_state.results
    currency_symbol = get_currency_symbol(results.get('currency', 'USD'))

    st.markdown("---")

    # Create tabs for different views
    tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
        "📊 Summary",
        "💻 VM Details",
        "💾 Storage Details",
        "💾 Backup Costs",
        "🌐 Network Costs",
        "📈 Analytics",
        "📥 Export"
    ])

    # TAB 1: Summary
    with tab1:
        st.header("Cost Summary")

        # Calculate optimal RI combination for contract duration
        contract_duration = results.get('contract_duration', {'total_months': 36})
        total_months = contract_duration['total_months']

        # Get actual pricing tiers from Azure API results
        pricing_tiers = results['total_cost_summary']['monthly_costs']

        if total_months > 0:
            ri_optimization = calculate_optimal_ri_combination(pricing_tiers, total_months)
            contract_total_cost = ri_optimization['optimal']['total_cost']
            effective_monthly_cost = contract_total_cost / total_months
        else:
            ri_optimization = None
            contract_total_cost = 0
            effective_monthly_cost = 0

        # Top-level metrics (3 columns instead of 4)
        col1, col2, col3 = st.columns(3)

        with col1:
            st.metric(
                "Total VMs",
                results['vm_cost_summary']['total_vms']
            )

        with col2:
            st.metric(
                "Effective Monthly Cost",
                f"{currency_symbol}{effective_monthly_cost:,.2f}",
                help="Average monthly cost over the contract duration (Total Cost ÷ Duration)"
            )

        with col3:
            duration_label = f"{contract_duration.get('years', 0)}y {contract_duration.get('months', 0)}m Total"
            st.metric(
                duration_label,
                f"{currency_symbol}{contract_total_cost:,.2f}",
                help="Total cost for contract duration using optimal RI combination"
            )

        # RI Optimization breakdown
        if ri_optimization and total_months > 0:
            st.divider()

            st.subheader("🎯 Reserved Instance Optimization")

            col1, col2 = st.columns([2, 1])

            with col1:
                st.markdown("**Optimal Strategy:**")
                st.success(f"✓ {ri_optimization['optimal']['breakdown']}")

                st.markdown(f"""
                **Cost Breakdown:**
                - Total Contract Cost: {currency_symbol}{ri_optimization['optimal']['total_cost']:,.2f}
                - Savings vs PAYG: {currency_symbol}{ri_optimization['savings']:,.2f} ({ri_optimization['savings_percentage']:.1f}%)
                - Contract Duration: {total_months} months ({contract_duration.get('years', 0)} years {contract_duration.get('months', 0)} months)
                - **Includes:** VM, Storage, Backup, and Network costs
                """)

            with col2:
                st.markdown("**Actual Azure Pricing:**")
                st.metric("PAYG Monthly", f"{currency_symbol}{ri_optimization['monthly_payg']:,.2f}")
                st.metric("1Y RI Monthly", f"{currency_symbol}{ri_optimization['monthly_1y_ri']:,.2f}",
                         delta=f"-{ri_optimization['actual_discount_1y']:.1f}%")
                st.metric("3Y RI Monthly", f"{currency_symbol}{ri_optimization['monthly_3y_ri']:,.2f}",
                         delta=f"-{ri_optimization['actual_discount_3y']:.1f}%")

            # Show comparison table
            with st.expander("📊 Compare All RI Combinations"):
                comparison_data = []
                for combo in ri_optimization['all_combinations']:
                    savings_vs_payg = ri_optimization['payg_total'] - combo['total_cost']
                    savings_pct = (savings_vs_payg / ri_optimization['payg_total'] * 100) if ri_optimization['payg_total'] > 0 else 0

                    comparison_data.append({
                        'Strategy': combo['name'],
                        'Combination': combo['breakdown'],
                        'Total Cost': f"{currency_symbol}{combo['total_cost']:,.2f}",
                        'Savings vs PAYG': f"{currency_symbol}{savings_vs_payg:,.2f}",
                        'Savings %': f"{savings_pct:.1f}%"
                    })

                comparison_df = pd.DataFrame(comparison_data)
                st.dataframe(comparison_df, use_container_width=True, hide_index=True)

                st.caption("💡 The optimal strategy minimizes total cost over the contract duration")

        st.divider()

        # Get network costs from stored results
        network_results = results.get('network_results', {
            'total_monthly_cost': 0,
            'total_with_margin': 0,
            'total_components': 0
        })

        # Cost breakdown by module (Monthly + Contract Duration Total)
        st.subheader("💰 Cost Breakdown by Module")
        col1, col2, col3, col4 = st.columns(4)

        # Calculate contract duration totals for each module using optimal RI strategy
        if ri_optimization and total_months > 0:
            vm_monthly = get_effective_monthly_cost(
                results['vm_cost_summary'],
                ri_optimization['optimal'],
                total_months
            )
            storage_monthly = get_effective_monthly_cost(
                results['storage_cost_summary'],
                ri_optimization['optimal'],
                total_months
            )
        else:
            # Fallback to 3Y RI if no optimization calculated
            vm_monthly = results['vm_cost_summary']['total_monthly_cost_ri_3y']
            storage_monthly = results['storage_cost_summary']['total_monthly_cost_ri_3y']

        vm_contract_total = vm_monthly * total_months
        storage_contract_total = storage_monthly * total_months

        backup_summary = results.get('backup_summary', {})
        backup_monthly = backup_summary.get('total_monthly_cost', 0)
        backup_contract_total = backup_monthly * total_months

        network_monthly = network_results['total_monthly_cost']
        network_contract_total = network_monthly * total_months

        with col1:
            st.subheader("💻 VM Costs")
            st.metric("Monthly Cost", f"{currency_symbol}{vm_monthly:,.2f}")
            st.metric(f"Contract Total ({total_months}m)", f"{currency_symbol}{vm_contract_total:,.2f}")
            st.caption(f"✓ {results['vm_cost_summary']['vms_with_pricing']} VMs | ⚠ {results['vm_cost_summary']['vms_without_match']} without match")

        with col2:
            st.subheader("💾 Storage Costs")
            st.metric("Monthly Cost", f"{currency_symbol}{storage_monthly:,.2f}")
            st.metric(f"Contract Total ({total_months}m)", f"{currency_symbol}{storage_contract_total:,.2f}")
            st.caption(f"✓ {results['storage_cost_summary']['vms_with_pricing']} VMs with pricing")

        with col3:
            st.subheader("💾 Backup Costs")
            if backup_summary:
                st.metric("Monthly Cost", f"{currency_symbol}{backup_monthly:,.2f}")
                st.metric(f"Contract Total ({total_months}m)", f"{currency_symbol}{backup_contract_total:,.2f}")
                st.caption(f"✓ {backup_summary.get('total_vms', 0)} VMs backed up")
            else:
                st.info("No backup data")

        with col4:
            st.subheader("🌐 Network Costs")
            st.metric("Monthly Cost", f"{currency_symbol}{network_monthly:,.2f}")
            st.metric(f"Contract Total ({total_months}m)", f"{currency_symbol}{network_contract_total:,.2f}")
            st.caption(f"✓ {network_results['total_components']} components")

        st.divider()

        # Cost distribution pie charts (using optimal RI strategy pricing)
        optimal_label = ri_optimization['optimal']['breakdown'] if ri_optimization else "3Y RI Pricing"
        st.subheader(f"Cost Distribution ({optimal_label})")
        col1, col2 = st.columns(2)

        with col1:
            backup_cost = results.get('backup_summary', {}).get('total_monthly_cost', 0)
            network_cost = network_results['total_monthly_cost']  # Use base cost without margin
            fig = go.Figure(data=[go.Pie(
                labels=['VM Costs', 'Storage Costs', 'Backup Costs', 'Network Costs'],
                values=[
                    vm_monthly,  # Already calculated with optimal strategy above
                    storage_monthly,  # Already calculated with optimal strategy above
                    backup_cost,
                    network_cost
                ],
                hole=.3,
                marker_colors=['#0078D4', '#50E6FF', '#107C10', '#FF6B6B']
            )])
            fig.update_layout(title="Cost Distribution", height=400)
            st.plotly_chart(fig, use_container_width=True)

        with col2:
            # Calculate effective compute cost based on optimal strategy
            if ri_optimization and total_months > 0:
                vm_compute_monthly = get_effective_monthly_cost(
                    {
                        'total_monthly_cost_payg': results['vm_cost_summary']['total_compute_cost_payg'],
                        'total_monthly_cost_ri_1y': results['vm_cost_summary']['total_compute_cost_ri_1y'],
                        'total_monthly_cost_ri_3y': results['vm_cost_summary']['total_compute_cost_ri_3y']
                    },
                    ri_optimization['optimal'],
                    total_months
                )
            else:
                vm_compute_monthly = results['vm_cost_summary']['total_compute_cost_ri_3y']

            fig = go.Figure(data=[go.Pie(
                labels=['Compute', 'Licensing'],
                values=[
                    vm_compute_monthly,
                    results['vm_cost_summary']['total_licensing_cost']
                ],
                hole=.3,
                marker_colors=['#0078D4', '#FFA500']
            )])
            fig.update_layout(title="VM Cost Breakdown", height=400)
            st.plotly_chart(fig, use_container_width=True)

        st.divider()

        # Excel Export Section
        st.subheader("📥 Export Analysis Results")
        st.markdown("Download a comprehensive Excel report with all module details for integration with your P&L.")

        col1, col2, col3 = st.columns([1, 2, 1])
        with col2:
            if st.button("📊 Generate Excel Report", type="primary", use_container_width=True):
                try:
                    with st.spinner("Generating Excel report..."):
                        # Create exporter instance
                        currency_code = results.get('currency', 'USD')
                        exporter = MigrationCostExporter(
                            results=results,
                            contract_duration=contract_duration,
                            currency_symbol=currency_symbol,
                            currency_code=currency_code,
                            ri_optimization=ri_optimization
                        )

                        # Generate Excel file
                        excel_data = exporter.generate_excel()

                        # Create download button
                        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                        filename = f"azure_migration_cost_analysis_{timestamp}.xlsx"

                        st.download_button(
                            label="⬇️ Download Excel Report",
                            data=excel_data,
                            file_name=filename,
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            use_container_width=True
                        )

                        st.success("✅ Excel report generated successfully!")

                        # Show what's included
                        st.info("""
                        **📋 Report Contents:**
                        - **Sheet 1:** Consolidated Totals (Fixed format for P&L integration)
                        - **Sheet 2:** VM Details (Dynamic)
                        - **Sheet 3:** Storage Details (Dynamic)
                        - **Sheet 4:** Network Details (Dynamic)
                        - **Sheet 5:** Backup Details (Dynamic)
                        """)

                except Exception as e:
                    st.error(f"Error generating Excel: {str(e)}")
                    st.exception(e)

        st.divider()

        st.info("💡 **Note:** All costs (VM, Storage, Backup, and Network) are included in the contract duration total calculations above. Network and Backup costs are PAYG-only (no Reserved Instance pricing available).")

    # TAB 2: VM Details
    with tab2:
        st.header("VM Mapping Results")

        # Filters
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            # Replace NaN with 'Unknown' in environment column
            if 'environment' in results['vm_results'].columns:
                results['vm_results']['environment'] = results['vm_results']['environment'].fillna('Unknown')
                env_options = results['vm_results']['environment'].unique().tolist()
            else:
                env_options = ['N/A']

            env_filter = st.multiselect(
                "Filter by Environment",
                options=env_options,
                default=env_options
            )

        with col2:
            # Replace NaN with 'Unknown' in OS column for filtering
            if 'os' in results['vm_results'].columns:
                results['vm_results']['os'] = results['vm_results']['os'].fillna('Unknown')
                os_options = results['vm_results']['os'].unique().tolist()
            else:
                os_options = ['N/A']

            os_filter = st.multiselect(
                "Filter by OS",
                options=os_options,
                default=os_options
            )

        with col3:
            pricing_filter = st.multiselect(
                "Filter by Pricing Status",
                options=results['vm_results']['pricing_available'].unique(),
                default=results['vm_results']['pricing_available'].unique()
            )

        with col4:
            confidence_filter = st.multiselect(
                "Filter by Confidence",
                options=results['vm_results']['confidence'].unique(),
                default=results['vm_results']['confidence'].unique()
            )

        # Apply filters
        if 'os' in results['vm_results'].columns:
            filtered_vm_df = results['vm_results'][
                (results['vm_results']['environment'].isin(env_filter)) &
                (results['vm_results']['os'].isin(os_filter)) &
                (results['vm_results']['pricing_available'].isin(pricing_filter)) &
                (results['vm_results']['confidence'].isin(confidence_filter))
            ]
        else:
            filtered_vm_df = results['vm_results'][
                (results['vm_results']['environment'].isin(env_filter)) &
                (results['vm_results']['pricing_available'].isin(pricing_filter)) &
                (results['vm_results']['confidence'].isin(confidence_filter))
            ]

        st.caption(f"Showing {len(filtered_vm_df)} of {len(results['vm_results'])} VMs")

        st.dataframe(filtered_vm_df, use_container_width=True, height=500)

        # Summary stats
        st.divider()
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.metric("Filtered VMs", len(filtered_vm_df))

        with col2:
            avg_score = filtered_vm_df['score'].apply(
                lambda x: float(x) if x != '0' else 0
            ).mean()
            st.metric("Avg Match Score", f"{avg_score:.0f}/100")

        with col3:
            high_conf = len(filtered_vm_df[filtered_vm_df['confidence'] == 'HIGH'])
            st.metric("High Confidence", high_conf)

        with col4:
            with_pricing = len(filtered_vm_df[filtered_vm_df['pricing_available'] == 'Yes'])
            st.metric("With Pricing", with_pricing)

    # TAB 3: Storage Details
    with tab3:
        st.header("Storage Mapping Results")

        # Filters
        col1, col2, col3 = st.columns(3)

        with col1:
            # Replace NaN with 'Unknown' in storage environment column
            if 'environment' in results['storage_results'].columns:
                results['storage_results']['environment'] = results['storage_results']['environment'].fillna('Unknown')
                storage_env_options = results['storage_results']['environment'].unique().tolist()
            else:
                storage_env_options = ['N/A']

            storage_env_filter = st.multiselect(
                "Filter by Environment",
                options=storage_env_options,
                default=storage_env_options,
                key="storage_env_filter"
            )

        with col2:
            # Replace NaN with 'Unknown' in storage_type column
            if 'storage_type' in results['storage_results'].columns:
                results['storage_results']['storage_type'] = results['storage_results']['storage_type'].fillna('Unknown')
                storage_type_options = results['storage_results']['storage_type'].unique().tolist()
            else:
                storage_type_options = ['N/A']

            storage_type_filter = st.multiselect(
                "Filter by Storage Type",
                options=storage_type_options,
                default=storage_type_options
            )

        with col3:
            storage_pricing_filter = st.multiselect(
                "Filter by Pricing Status",
                options=results['storage_results']['pricing_available'].unique(),
                default=results['storage_results']['pricing_available'].unique(),
                key="storage_pricing_filter"
            )

        # Apply filters
        filtered_storage_df = results['storage_results'][
            (results['storage_results']['environment'].isin(storage_env_filter)) &
            (results['storage_results']['storage_type'].isin(storage_type_filter)) &
            (results['storage_results']['pricing_available'].isin(storage_pricing_filter))
        ]

        st.caption(f"Showing {len(filtered_storage_df)} of {len(results['storage_results'])} VMs")

        st.dataframe(filtered_storage_df, use_container_width=True, height=500)

    # TAB 4: Backup Costs
    with tab4:
        st.header("Azure Backup Costs")

        backup_summary = results.get('backup_summary', {})
        backup_df = results.get('backup_results', pd.DataFrame())

        if backup_df.empty or not backup_summary:
            st.warning("⚠️ No backup cost data available")
        else:
            # Backup Summary Metrics
            col1, col2, col3, col4 = st.columns(4)

            with col1:
                st.metric("Total VMs", backup_summary.get('total_vms', 0))
            with col2:
                st.metric("HANA VMs", backup_summary.get('hana_vms', 0))
            with col3:
                st.metric("Non-HANA DB VMs", backup_summary.get('non_hana_db_vms', 0))
            with col4:
                st.metric("App Server VMs", backup_summary.get('standard_vms', 0))

            st.divider()

            # Cost Summary
            col1, col2, col3 = st.columns(3)

            with col1:
                st.metric(
                    "Total Monthly Backup Cost",
                    f"{currency_symbol}{backup_summary.get('total_monthly_cost', 0):,.2f}"
                )
            with col2:
                st.metric(
                    "Total Annual Backup Cost",
                    f"{currency_symbol}{backup_summary.get('total_annual_cost', 0):,.2f}"
                )
            with col3:
                st.metric(
                    "Total Backup Storage",
                    f"{backup_summary.get('total_backup_storage_gb', 0):,.2f} GB"
                )

            st.divider()

            # Breakdown by VM Type
            col1, col2, col3 = st.columns(3)

            with col1:
                st.metric(
                    "HANA Monthly Cost",
                    f"{currency_symbol}{backup_summary.get('hana_monthly_cost', 0):,.2f}"
                )
            with col2:
                st.metric(
                    "Non-HANA DB Monthly Cost",
                    f"{currency_symbol}{backup_summary.get('non_hana_db_monthly_cost', 0):,.2f}"
                )
            with col3:
                st.metric(
                    "App Server Monthly Cost",
                    f"{currency_symbol}{backup_summary.get('standard_monthly_cost', 0):,.2f}"
                )

            st.divider()

            # Detailed Backup Costs Table
            st.subheader("Detailed Backup Costs by VM")

            # Select columns to display
            display_cols = ['vm_name', 'vm_type', 'database_type', 'ram_gb', 'storage_gb',
                           'quantity', 'environment', 'backup_storage_gb', 'total_monthly_cost']

            # Filter to available columns
            available_cols = [col for col in display_cols if col in backup_df.columns]

            if available_cols:
                display_df = backup_df[available_cols].copy()

                # Format numeric columns
                if 'backup_storage_gb' in display_df.columns:
                    display_df['backup_storage_gb'] = display_df['backup_storage_gb'].apply(lambda x: f"{x:,.2f}")
                if 'total_monthly_cost' in display_df.columns:
                    display_df['total_monthly_cost'] = display_df['total_monthly_cost'].apply(lambda x: f"{currency_symbol}{x:,.2f}")

                st.dataframe(display_df, use_container_width=True, height=400)
            else:
                st.dataframe(backup_df, use_container_width=True, height=400)

            # Backup Cost Charts
            st.divider()
            st.subheader("Backup Cost Visualization")

            col1, col2 = st.columns(2)

            with col1:
                # Cost by VM Type
                vm_type_data = backup_df.groupby('vm_type')['total_monthly_cost'].sum().reset_index()
                fig = px.pie(
                    vm_type_data,
                    values='total_monthly_cost',
                    names='vm_type',
                    title='Monthly Backup Cost by VM Type',
                    hole=0.4
                )
                st.plotly_chart(fig, use_container_width=True)

            with col2:
                # Top 10 VMs by Backup Cost
                top_vms = backup_df.nlargest(10, 'total_monthly_cost')[['vm_name', 'total_monthly_cost']]
                fig = px.bar(
                    top_vms,
                    x='total_monthly_cost',
                    y='vm_name',
                    orientation='h',
                    title='Top 10 VMs by Backup Cost',
                    labels={'total_monthly_cost': f'Monthly Cost ({currency_symbol})', 'vm_name': 'VM Name'}
                )
                st.plotly_chart(fig, use_container_width=True)

    # TAB 5: Network Costs
    with tab5:
        st.header("🌐 Network Infrastructure Costs")

        # Get network costs from stored results
        network_results = results.get('network_results', {
            'total_monthly_cost': 0,
            'total_with_margin': 0,
            'total_components': 0,
            'margin_amount': 0,
            'total_annual_cost': 0,
            'components': []
        })

        # Display summary
        col1, col2, col3 = st.columns(3)

        with col1:
            st.metric("Total Components", network_results['total_components'])
        with col2:
            st.metric("Monthly Cost", f"{currency_symbol}{network_results['total_monthly_cost']:,.2f}")
        with col3:
            st.metric("Annual Cost", f"{currency_symbol}{network_results['total_monthly_cost'] * 12:,.2f}")

        st.divider()

        # Component details table
        st.subheader("Network Component Cost Details")

        if network_results['components']:
            components_df = pd.DataFrame(network_results['components'])

            # Format display
            display_cols = ['component_name', 'component_type', 'region', 'quantity',
                           'unit_monthly_cost', 'total_monthly_cost', 'additional_info']
            available_cols = [col for col in display_cols if col in components_df.columns]

            if available_cols:
                display_df = components_df[available_cols].copy()

                # Format currency columns
                if 'unit_monthly_cost' in display_df.columns:
                    display_df['unit_monthly_cost'] = display_df['unit_monthly_cost'].apply(
                        lambda x: f"{currency_symbol}{x:,.2f}"
                    )
                if 'total_monthly_cost' in display_df.columns:
                    display_df['total_monthly_cost'] = display_df['total_monthly_cost'].apply(
                        lambda x: f"{currency_symbol}{x:,.2f}"
                    )

                st.dataframe(display_df, use_container_width=True, height=500)
            else:
                st.dataframe(components_df, use_container_width=True, height=500)

        st.divider()

        # Cost visualization
        st.subheader("Network Cost Breakdown")

        col1, col2 = st.columns(2)

        with col1:
            # Cost by component type
            if network_results['components']:
                comp_costs = pd.DataFrame(network_results['components'])
                fig = px.pie(
                    comp_costs,
                    values='total_monthly_cost',
                    names='component_name',
                    title='Monthly Cost by Network Component',
                    hole=0.4
                )
                st.plotly_chart(fig, use_container_width=True)

        with col2:
            # Top components by cost
            if network_results['components']:
                top_comps = comp_costs.nlargest(10, 'total_monthly_cost')[['component_name', 'total_monthly_cost']]
                fig = px.bar(
                    top_comps,
                    x='total_monthly_cost',
                    y='component_name',
                    orientation='h',
                    title='Top Components by Cost',
                    labels={'total_monthly_cost': f'Monthly Cost ({currency_symbol})', 'component_name': 'Component'}
                )
                st.plotly_chart(fig, use_container_width=True)

        st.info(
            "ℹ️ **To modify network components**, go back to the Network Configuration section on the main page (before file upload). "
            "This tab shows the calculated costs based on your configured components."
        )

    # TAB 6: Analytics
    with tab6:
        st.header("Analytics & Insights")

        # VM Cost by Environment (using 3Y RI pricing)
        st.subheader("VM Costs by Environment")

        env_costs = results['vm_results'][results['vm_results']['pricing_available'] == 'Yes'].copy()
        env_costs['cost'] = env_costs['total_cost_ri_3y'].apply(
            lambda x: float(x) if x != 'N/A' else 0
        )

        env_summary = env_costs.groupby('environment')['cost'].sum().reset_index()

        fig = px.bar(
            env_summary,
            x='environment',
            y='cost',
            title="Monthly VM Costs by Environment",
            labels={'cost': f'Monthly Cost ({results.get("currency", "USD")})', 'environment': 'Environment'},
            color='cost',
            color_continuous_scale='Blues'
        )
        st.plotly_chart(fig, use_container_width=True)

        # Storage Type Distribution
        st.subheader("Storage Type Distribution")

        col1, col2 = st.columns(2)

        with col1:
            storage_type_counts = results['storage_results']['storage_type'].value_counts()

            fig = px.pie(
                values=storage_type_counts.values,
                names=storage_type_counts.index,
                title="VMs by Storage Type"
            )
            st.plotly_chart(fig, use_container_width=True)

        with col2:
            # Use pricing tier consistent with optimal strategy
            pricing_tier = get_primary_pricing_tier(ri_optimization)
            storage_costs = results['storage_results'][
                results['storage_results']['pricing_available'] == 'Yes'
            ].copy()
            storage_costs['cost'] = storage_costs[f'total_monthly_cost_{pricing_tier}'].apply(
                lambda x: float(x) if x != 'N/A' else 0
            )

            storage_type_cost = storage_costs.groupby('storage_type')['cost'].sum().reset_index()

            fig = px.bar(
                storage_type_cost,
                x='storage_type',
                y='cost',
                title="Storage Costs by Type",
                labels={'cost': f'Monthly Cost ({results.get("currency", "USD")})', 'storage_type': 'Storage Type'},
                color='cost',
                color_continuous_scale='Teal'
            )
            st.plotly_chart(fig, use_container_width=True)

    # TAB 7: Export
    with tab7:
        st.header("Export Results")

        st.markdown("Download your analysis results in CSV format")

        col1, col2 = st.columns(2)

        with col1:
            st.subheader("💻 VM Mapping Results")
            st.download_button(
                label="📥 Download VM Results (CSV)",
                data=results['vm_results'].to_csv(index=False).encode('utf-8'),
                file_name=f"vm_mapping_results_{results['region']}.csv",
                mime="text/csv",
                use_container_width=True
            )
            st.caption(f"{len(results['vm_results'])} VMs")

        with col2:
            st.subheader("💾 Storage Mapping Results")
            st.download_button(
                label="📥 Download Storage Results (CSV)",
                data=results['storage_results'].to_csv(index=False).encode('utf-8'),
                file_name=f"storage_mapping_results_{results['region']}.csv",
                mime="text/csv",
                use_container_width=True
            )
            st.caption(f"{len(results['storage_results'])} VMs")

        st.divider()

        # Combined export
        st.subheader("📊 Combined Export")

        combined_df = pd.merge(
            results['vm_results'],
            results['storage_results'],
            on='vm_name',
            how='outer',
            suffixes=('_vm', '_storage')
        )

        st.download_button(
            label="📥 Download Combined Results (CSV)",
            data=combined_df.to_csv(index=False).encode('utf-8'),
            file_name=f"combined_migration_results_{results['region']}.csv",
            mime="text/csv",
            use_container_width=True
        )

        st.caption(f"{len(combined_df)} VMs with VM and Storage details combined")

else:
    st.info("👆 Upload an Excel file and click 'Analyze & Estimate Costs' to get started")

    with st.expander("📖 How it works"):
        st.markdown("""
        ### Three-Step Process

        1. **AI Extraction** - GPT-4 intelligently extracts infrastructure data from your Excel file
           - Automatically detects column headers
           - Handles any Excel format
           - Normalizes data for consistency

        2. **VM Mapping** - Maps on-premise VMs to Azure SAP-certified SKUs
           - Intelligent workload classification (HANA, Database, App Server)
           - Like-to-like sizing recommendations
           - 3-year Reserved Instance pricing
           - OS licensing costs included

        3. **Storage Mapping** - Calculates Azure managed disk configurations
           - HANA-specific storage based on RAM
           - Cost-optimized disk combinations
           - Premium SSD for databases
           - Standard SSD for app servers

        ### What you get

        - Complete cost breakdown (compute, licensing, storage)
        - Monthly, annual, and 3-year cost estimates
        - Detailed VM and storage recommendations
        - Interactive analytics and charts
        - Downloadable CSV reports
        """)

# Footer
st.markdown("---")
st.caption("Built with Streamlit • Powered by OpenAI GPT-4 • Azure Retail Pricing API")
