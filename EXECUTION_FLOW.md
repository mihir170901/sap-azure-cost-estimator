# SAP to Azure Migration Cost Estimator - Complete Execution Flow

## 🔄 Overview

This document describes the complete execution flow from BOM (Bill of Materials) upload to final cost analysis and Excel export.

---

## Architecture

```
USER UPLOADS BOM (Excel file)
         ↓
┌────────────────────────────────────────────────────────────────┐
│ FILE: app.py (Line 1003-1330)                                  │
│ Main Orchestrator                                              │
└────────────────────────────────────────────────────────────────┘
```

---

## STAGE 1: BOM Upload & Initialization

**Location:** `app.py` lines 1003-1035

### Input
- User uploads Excel file via Streamlit file uploader (app.py:824)

### Process
```python
# Save uploaded file temporarily
temp_excel = "streamlit_app/temp_upload.xlsx"

# Define output paths
extracted_csv = "streamlit_app/extracted_infrastructure.csv"
vm_results_csv = "streamlit_app/output/vm_mapping_results.csv"
storage_results_csv = "streamlit_app/output/storage_mapping_results.csv"

# Load data file paths
azure_skus_json = "streamlit_app/data/sap_certified_vms.json"
licensing_json = "streamlit_app/data/os_licensing_costs.json"
storage_config_json = "streamlit_app/data/storage_mapping_config.json"
```

---

## STAGE 2: AI-Powered BOM Extraction

```
┌─────────────────────────────────────────────────────────────────┐
│ FILE: ai_extractor.py                                           │
│ CLASS: AIInfrastructureExtractor                                │
└─────────────────────────────────────────────────────────────────┘
```

### Called At
`app.py:1050-1057`

### Input
- `temp_excel` (uploaded Excel file)
- `extracted_csv` (output path)
- Azure OpenAI credentials (API key, endpoint, deployment)

### Function
```python
extractor.extract(temp_excel, extracted_csv)
```

### Process (ai_extractor.py)

#### 1. Read Excel Preview (lines 74-106)
- Reads first 100 rows from Excel
- Preserves original structure (any format)

#### 2. AI Analysis (lines 108-166)
- Sends raw Excel data to GPT-4
- Prompts AI to identify:
  - Header row location
  - Column mappings for 8 target fields

#### 3. Column Mapping (lines 168-200)
AI returns JSON mapping like:
```json
{
  "header_row": 2,
  "vm_name_column": "Server Name",
  "cpu_column": "vCPU",
  "ram_column": "RAM (GB)",
  "disk_column": "Disk (GB)",
  "os_column": "Operating System",
  "database_column": "Database",
  "environment_column": "Environment",
  "quantity_column": "Quantity"
}
```

#### 4. Data Extraction (lines 264-334)
- Re-reads Excel from header row
- Maps columns using AI's mapping
- Normalizes environment values (Dev→Development)
- Defaults Quantity to 1 if missing

### Output

**Returns:** `extracted_df` (DataFrame)
**Saves to:** `extracted_infrastructure.csv`

**CSV Columns (8 fields):**
```
VM Name, CPU, RAM, Disk, Operating System, Database Name/Type, Environment, Quantity
```

### Post-Processing (app.py:1070-1097)

```python
# Add primary key
extracted_df.insert(0, 'row_id', range(len(extracted_df)))

# Normalize VM names (remove unicode artifacts)
extracted_df['vm_name'] = extracted_df['vm_name'].apply(normalize_vm_name)

# Save updated CSV
extracted_df.to_csv(extracted_csv)
```

**Final CSV Columns (9 fields):**
```
row_id, VM Name, CPU, RAM, Disk, Operating System, Database Name/Type, Environment, Quantity
```

---

## STAGE 3: VM Mapping to Azure SKUs

```
┌─────────────────────────────────────────────────────────────────┐
│ FILE: vm_mapper.py                                              │
│ FUNCTION: run()                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Called At
`app.py:1110-1118`

### Input
```python
vm_mapper.run(
    input_csv="extracted_infrastructure.csv",
    azure_skus_json="data/sap_certified_vms.json",
    licensing_json="data/os_licensing_costs.json",
    output_csv="output/vm_mapping_results.csv",
    region="eastus",
    secondary_region="westus",
    currency="USD"
)
```

### Process (vm_mapper.py)

#### 1. Load Inputs (lines 740-780)
- Read `extracted_infrastructure.csv`
- Load SAP certified VMs JSON (84KB, ~200 SKUs)
- Load OS licensing costs JSON

#### 2. For Each VM Row:

##### a. SKU Recommendation (lines 784-1050)
- Analyzes: CPU, RAM, Database type, Environment
- Rules-based matching:
  - HANA → M-series (memory-optimized)
  - Oracle/DB → E-series
  - App servers → D-series
- Considers production vs dev environments
- Returns best matching Azure SKU

##### b. Pricing Lookup (lines 1060-1120)
- Calls Azure Retail Prices API
- Gets 3 pricing tiers per VM:
  - **PAYG** (Pay-as-you-go)
  - **RI 1Y** (1-year reserved instance)
  - **RI 3Y** (3-year reserved instance)
- API URL: `https://prices.azure.com/api/retail/prices`
- Filter: SKU name, region, currency

##### c. OS Licensing Calculation (lines 1130-1180)
- Calculates per-vCPU costs for:
  - Windows Server
  - SQL Server (Standard/Enterprise)
  - RHEL, SLES
- Formula: `vCPU × cost_per_vcore × quantity`

#### 3. Calculate Total Costs (lines 1200-1240)
```python
total_cost_payg = (compute_cost_payg + licensing_cost) × quantity
total_cost_ri_1y = (compute_cost_ri_1y + licensing_cost) × quantity
total_cost_ri_3y = (compute_cost_ri_3y + licensing_cost) × quantity
```

### Output

**Saves to:** `vm_mapping_results.csv`

**CSV Columns (40+ fields):**
```
row_id, vm_name, environment, database_type, quantity,
recommended_sku, vcpu, ram_gb, region,
compute_cost_payg, compute_cost_ri_1y, compute_cost_ri_3y,
licensing_cost_usd, total_licensing_cost_usd,
total_compute_cost_payg, total_compute_cost_ri_1y, total_compute_cost_ri_3y,
total_cost_payg, total_cost_ri_1y, total_cost_ri_3y,
pricing_available, match_reasoning
```

---

## STAGE 3.5: Private Link Calculation

```
┌─────────────────────────────────────────────────────────────────┐
│ FILE: app.py                                                    │
│ FUNCTIONS: calculate_total_production_hana_ram()               │
│            calculate_private_link_outbound_data()              │
└─────────────────────────────────────────────────────────────────┘
```

### Called At
`app.py:1128-1134`

### Input
```python
calculate_total_production_hana_ram(vm_results_df)
```

### Process

#### 1. Filter Production HANA VMs
- Filter `vm_results_df` for:
  - `environment` contains 'prod' or 'prd' (case insensitive)
  - `database_type` contains 'hana' (case insensitive)

#### 2. Calculate Total RAM
- Sum: `ram_gb × quantity` for all matching rows

#### 3. Calculate Private Link Outbound Data
**Formula:**
```python
# Default parameters
num_users = 200 (configurable)
usage_per_user_mb = 5.0 (hardcoded)
active_period = 0.7 (70%, hardcoded)

# Calculation
user_data_gb = (num_users × usage_per_user_mb × active_period × 8 hrs × 22 days) / 1024 / 1024
total_outbound_gb = user_data_gb + production_hana_ram_gb
```

### Output
- Updates `st.session_state.network_components['Private Link']['outbound_data_gb']`

---

## STAGE 4: Storage Mapping

```
┌─────────────────────────────────────────────────────────────────┐
│ FILE: storage_mapper.py                                         │
│ FUNCTION: run()                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Called At
`app.py:1150-1159`

### Input
```python
storage_mapper.run(
    config_path="data/storage_mapping_config.json",
    input_csv="extracted_infrastructure.csv",
    vm_mapping_csv="output/vm_mapping_results.csv",
    output_csv="output/storage_mapping_results.csv",
    region="eastus",
    secondary_region="westus",
    currency="USD",
    growth_factor=1.1
)
```

### Process (storage_mapper.py)

#### 1. Load Inputs (lines 94-180)
- Read `extracted_infrastructure.csv` (on-prem specs)
- Read `vm_mapping_results.csv` (Azure SKU details)
- Load storage configuration JSON
- Match rows by `row_id` (primary key)

#### 2. Classify VMs (lines 600-780)

##### HANA DBs
- Condition: `database_type` contains 'hana'
- Storage based on Azure VM RAM (not disk)
- Lookup from storage config by RAM size

##### Non-HANA DBs
- Databases: Oracle, SQL Server, MaxDB, ASE, Sybase
- Storage = on-prem disk × growth_factor
- Example: 500GB × 1.1 = 550GB

##### App Servers
- All other VMs
- Base storage from config

#### 3. Storage Configuration (lines 610-760)
For each VM type, determines:
- Disk types (Premium SSD, Standard SSD)
- Number of disks
- Disk sizes (P30, P40, etc.)
- IOPS, throughput

#### 4. Pricing Lookup (lines 800-920)
- Calls Azure Retail Prices API
- Gets managed disk pricing for 3 tiers:
  - PAYG
  - RI 1Y
  - RI 3Y

#### 5. Calculate Total Storage Costs (lines 950-1020)
```python
total_monthly_cost_payg = sum(disk_costs_payg) × quantity
total_monthly_cost_ri_1y = sum(disk_costs_ri_1y) × quantity
total_monthly_cost_ri_3y = sum(disk_costs_ri_3y) × quantity
```

### Output

**Saves to:** `storage_mapping_results.csv`

**CSV Columns (30+ fields):**
```
row_id, vm_name, environment, quantity, storage_type,
provisioned_storage_gb, disk_configuration,
total_monthly_cost_payg, total_monthly_cost_ri_1y, total_monthly_cost_ri_3y,
pricing_available, region, currency
```

---

## STAGE 5: Backup Cost Calculation

```
┌─────────────────────────────────────────────────────────────────┐
│ FILE: backup_calculator.py                                      │
│ CLASS: AzureBackupCalculator                                    │
│ FILE: azure_backup_pricing_api.py                              │
│ CLASS: AzureBackupPricingAPI                                    │
└─────────────────────────────────────────────────────────────────┘
```

### Called At
`app.py:1176-1201`

### Input
```python
backup_calc = AzureBackupCalculator(
    storage_csv_path="output/storage_mapping_results.csv",
    region="eastus",
    currency="USD"
)

backup_results = backup_calc.calculate_backup_costs(
    retention_policy={
        'daily_retention_days': 7,
        'weekly_retention_weeks': 2,
        'monthly_retention_months': 1,
        'yearly_retention_years': 1,
        'log_retention_days': 7
    },
    non_hana_config={
        'compression': 0.5,
        'disk_backup_days': 1,
        'daily_retention_days': 7,
        'weekly_retention_weeks': 2,
        'monthly_retention_months': 3,
        'os_disk_gb': 64,
        'swap_fs_gb': 64,
        'usr_sap_gb': 128
    }
)
```

### Process (backup_calculator.py)

#### 1. Load Storage Data (lines 50-120)
- Read `storage_mapping_results.csv`
- Extract: VM name, storage type, storage size, environment

#### 2. Classify Backup Strategy (lines 140-180)
- **HANA DBs:** Special backup (protected instance + storage)
- **Non-HANA DBs:** Database backup + disk backup
- **Standard VMs:** Protected instance + backup storage

#### 3. For Each VM Type:

##### a. HANA Backup (lines 200-280)
- Get HANA backup pricing from Azure API
- Components:
  - Protected Instance cost (per server)
  - Backup Storage cost (per GB)
- Calculates retention impact:
```python
backup_size = storage_size × retention_factor
monthly_cost = protected_instance_cost + (backup_size × storage_cost)
```

##### b. Non-HANA DB Backup (lines 300-400)
- Database backup with compression
- OS disk backup
- Additional disk backups (SWAP, USR/SAP)
- Formula:
```python
db_backup_size = storage_size × compression × retention_days
total_backup_storage = db_backup_size + os_disk + swap + usr_sap
monthly_cost = total_backup_storage × backup_storage_rate
```

##### c. Standard VM Backup (lines 420-480)
- Protected instance + backup storage
- Similar to HANA but simpler retention

#### 4. Pricing API Calls (azure_backup_pricing_api.py)
- Gets backup pricing from Azure Retail Prices API
- Filters by region, currency
- Returns per-GB and per-instance costs

### Output

**Returns:** Dictionary with backup details

```python
{
    'success': True,
    'summary': {
        'total_vms': 50,
        'total_monthly_cost': 1250.00
    },
    'details': [
        {
            'row_id': 1,
            'vm_name': 'HANA-PRD-01',
            'backup_type': 'HANA',
            'monthly_cost': 450.00,
            'storage_gb': 5000
        },
        ...
    ]
}
```

**Important:** Backup is **PAYG ONLY** (no RI pricing)

---

## STAGE 6: Network Cost Estimation

```
┌─────────────────────────────────────────────────────────────────┐
│ FILE: network_estimator_direct.py                              │
│ CLASS: NetworkCostEstimatorDirect                              │
│ FILE: azure_network_pricing_api.py                            │
│ CLASS: AzureNetworkPricingAPI                                  │
└─────────────────────────────────────────────────────────────────┘
```

### Called At
`app.py:1270-1276`

### Input
```python
network_estimator = NetworkCostEstimatorDirect()
network_results = network_estimator.estimate_costs(
    components=st.session_state.network_components,  # 13 default components
    primary_region="eastus",
    secondary_region="westus",
    margin_percentage=0
)
```

### Components (from st.session_state.network_components)

13 default network components:
1. **Private Link** - Endpoints + data transfer (outbound calculated dynamically)
2. **Public IP** - Static IPs + IP prefixes
3. **VNet Peering** - Intra/inter-region peering
4. **Bandwidth** - Data transfer
5. **Application Gateway** - WAF, compute units
6. **VPN Gateway** - Site-to-site VPN
7. **Azure Firewall** - Network security
8. **Load Balancer** - Standard/Basic SKU
9. **Key Vault** - HSM keys, certificates
10. **Azure Monitor** - Logs, metrics
11. **Defender for Cloud** - Security posture
12. **Azure Files** - File storage
13. **Front Door** - CDN + WAF

### Process (network_estimator_direct.py)

#### 1. For Each Component (lines 60-380)
- Identifies service type
- Calls specific pricing function

#### 2. Service-Specific Pricing (azure_network_pricing_api.py)

Each service has dedicated function:
- `get_vpn_gateway_pricing()` - Hourly + data transfer
- `get_application_gateway_pricing()` - Compute units + connections
- `get_firewall_pricing()` - Hourly + data processed
- `get_private_link_pricing()` - Endpoints + data transfer
- ... (13 total service types)

#### 3. API Calls
- Azure Retail Prices API per service
- Filters by: service type, SKU, region

#### 4. Cost Calculation
- Sums component costs
- Applies margin (currently 0%)

### Output

```python
{
    'total_monthly_cost': 2450.00,
    'components': [
        {
            'component_name': 'Private Link',
            'service_type': 'Private Link',
            'monthly_cost': 125.50,
            'details': {...}
        },
        ...
    ]
}
```

**Important:** Network is **PAYG ONLY** (no RI pricing)

---

## STAGE 7: Cost Consolidation & RI Optimization

**Location:** `app.py` lines 1216-1338

### Process

#### 1. Aggregate Costs (lines 1220-1280)

```python
# VM Costs (3 tiers)
total_vm_cost_payg = sum(vm_results_df['total_cost_payg'])
total_vm_cost_ri_1y = sum(vm_results_df['total_cost_ri_1y'])
total_vm_cost_ri_3y = sum(vm_results_df['total_cost_ri_3y'])

# Storage Costs (3 tiers)
total_storage_cost_payg = sum(storage_results_df['total_monthly_cost_payg'])
total_storage_cost_ri_1y = sum(storage_results_df['total_monthly_cost_ri_1y'])
total_storage_cost_ri_3y = sum(storage_results_df['total_monthly_cost_ri_3y'])

# Backup (PAYG only)
total_backup_cost = backup_summary['total_monthly_cost']

# Network (PAYG only)
total_network_cost = network_results['total_monthly_cost']
```

#### 2. Consolidate Monthly Costs (lines 1290-1320)

```python
monthly_costs = {
    'payg': vm_payg + storage_payg + backup + network,
    'ri_1y': vm_ri_1y + storage_ri_1y + backup + network,
    'ri_3y': vm_ri_3y + storage_ri_3y + backup + network
}
```

#### 3. RI Optimization (lines 1439-1536)

Function: `calculate_optimal_ri_combination()`

Compares 3 strategies for contract duration (e.g., 48 months):

##### Strategy A: Max 3Y RI
```python
num_3y_ris = contract_months // 36  # e.g., 48 // 36 = 1
remaining_months = contract_months % 36  # 48 % 36 = 12
num_1y_ris = remaining_months // 12  # 12 // 12 = 1
payg_months = remaining_months % 12  # 12 % 12 = 0

total_cost = (num_3y_ris × 36 × monthly_ri_3y) +
             (num_1y_ris × 12 × monthly_ri_1y) +
             (payg_months × monthly_payg)
```

##### Strategy B: Max 1Y RI
```python
num_1y_ris = contract_months // 12  # 48 // 12 = 4
payg_months = contract_months % 12  # 48 % 12 = 0

total_cost = (num_1y_ris × 12 × monthly_ri_1y) +
             (payg_months × monthly_payg)
```

##### Strategy C: Full PAYG
```python
total_cost = contract_months × monthly_payg
```

Returns cheapest strategy with breakdown.

#### 4. Store in Session State (lines 1282-1338)

```python
st.session_state.results = {
    'extracted_data': extracted_df,
    'vm_results': vm_results_df,
    'storage_results': storage_results_df,
    'backup_results': backup_df,
    'vm_cost_summary': {...},
    'storage_cost_summary': {...},
    'backup_summary': {...},
    'network_results': {...},
    'total_cost_summary': {
        'monthly_costs': {'payg': ..., 'ri_1y': ..., 'ri_3y': ...},
        'annual_costs': {...}
    },
    'region': 'eastus',
    'currency': 'USD',
    'contract_duration': {'years': 3, 'months': 0}
}
```

---

## STAGE 8: Results Display

**Location:** `app.py` lines 1345-2280

### 7 Tabs

#### Tab 1: Summary (lines 1507-1667)
- Effective monthly cost
- Contract total cost
- RI optimization recommendation
- Cost breakdown pie chart
- Module-wise costs table

#### Tab 2: VM Details (lines 1669-1748)
- Full VM mapping results table
- SKU recommendations
- Pricing per VM (3 tiers)
- Licensing costs
- Match reasoning

#### Tab 3: Storage Details (lines 1750-1844)
- Storage configuration per VM
- Disk types and sizes
- Costs by storage type (HANA, Non-HANA, App)

#### Tab 4: Backup Costs (lines 1846-1934)
- Per-VM backup breakdown
- Backup type classification
- Retention policy impact

#### Tab 5: Network Costs (lines 1936-2036)
- Component-wise breakdown
- Service type costs
- Private Link calculation details

#### Tab 6: Analytics (lines 2038-2130)
- Cost trend charts
- Distribution graphs
- Comparison visualizations

#### Tab 7: Export (lines 2132-2280)
- Export to Excel
- CSV downloads per module
- Combined results export

---

## STAGE 9: Excel Export

```
┌─────────────────────────────────────────────────────────────────┐
│ FILE: excel_exporter.py                                         │
│ CLASS: MigrationCostExporter                                    │
└─────────────────────────────────────────────────────────────────┘
```

### Called At
`app.py:2150-2165`

### Input
```python
exporter = MigrationCostExporter(
    results=st.session_state.results,
    contract_duration=st.session_state.results['contract_duration'],
    currency=st.session_state.results['currency']
)

excel_buffer = exporter.export_to_excel()
```

### Process (excel_exporter.py)

#### 1. Create Excel Workbook
Uses `openpyxl` library

#### 2. Generate Multiple Sheets

**Sheet 1: Consolidated Summary**
- Total costs (monthly/annual/contract)
- RI optimization recommendation
- Module breakdown

**Sheet 2: Cost Breakdown**
- VM costs
- Storage costs
- Backup costs
- Network costs

**Sheet 3: RI Optimization**
- Strategy comparison
- Savings analysis

**Sheet 4: VM Details**
- Full VM mapping table

**Sheet 5: Storage Details**
- Full storage configuration

**Sheet 6: Backup Details**
- Backup cost breakdown

**Sheet 7: Network Details**
- Network component costs

#### 3. Apply Formatting
- Header styles (blue background)
- Total rows (gold background)
- Borders, alignment
- Column widths

### Output
- Returns BytesIO buffer
- User downloads as: `azure_migration_cost_analysis_YYYYMMDD_HHMMSS.xlsx`

---

## Data Flow Summary

```
BOM Upload (Excel)
    ↓
[ai_extractor.py] → extracted_infrastructure.csv (9 columns)
    ↓
[app.py] → Add row_id, normalize VM names
    ↓
[vm_mapper.py] → vm_mapping_results.csv (40+ columns)
    ↓
[app.py] → Calculate Private Link (from vm_results_df)
    ↓
[storage_mapper.py] → storage_mapping_results.csv (30+ columns)
    ↓
[backup_calculator.py] → backup_details (dict)
    ↓
[network_estimator_direct.py] → network_results (dict)
    ↓
[app.py] → Consolidate costs, RI optimization
    ↓
[app.py] → Display in 7 tabs
    ↓
[excel_exporter.py] → Excel download (7 sheets)
```

---

## Key Data Structures

### Primary Key
- **`row_id`** - Used to match VMs across all modules (VM → Storage → Backup)

### Pricing Tiers
1. **PAYG** - Pay-as-you-go (on-demand)
2. **RI 1Y** - 1-year reserved instance
3. **RI 3Y** - 3-year reserved instance

**Note:** Backup and Network are **PAYG ONLY** (no RI pricing available)

### Cost Formula
```
Total Monthly Cost (PAYG) = VM_PAYG + Storage_PAYG + Backup_PAYG + Network_PAYG
Total Monthly Cost (RI 1Y) = VM_RI1Y + Storage_RI1Y + Backup_PAYG + Network_PAYG
Total Monthly Cost (RI 3Y) = VM_RI3Y + Storage_RI3Y + Backup_PAYG + Network_PAYG
```

---

## File Dependencies

### Core Files
- `app.py` - Main orchestrator (25,000+ lines)
- `ai_extractor.py` - BOM parsing with AI
- `vm_mapper.py` - VM to Azure SKU mapping
- `storage_mapper.py` - Storage configuration
- `backup_calculator.py` - Backup cost calculation
- `network_estimator_direct.py` - Network cost estimation
- `azure_backup_pricing_api.py` - Backup pricing API
- `azure_network_pricing_api.py` - Network pricing API
- `excel_exporter.py` - Excel export functionality

### Data Files
- `data/sap_certified_vms.json` (84KB) - SAP-certified Azure SKUs
- `data/os_licensing_costs.json` (1.3KB) - OS licensing costs
- `data/storage_mapping_config.json` (12KB) - Storage configuration rules

### Output Files
- `temp_upload.xlsx` - Temporary uploaded file
- `extracted_infrastructure.csv` - AI-extracted data
- `output/vm_mapping_results.csv` - VM mapping results
- `output/storage_mapping_results.csv` - Storage mapping results
- `azure_migration_cost_analysis_*.xlsx` - Final Excel export

---

## External API Calls

### 1. Azure OpenAI API
- **Usage:** BOM parsing and column mapping
- **Endpoint:** Configured via environment variables
- **Model:** GPT-4
- **Frequency:** Once per BOM upload

### 2. Azure Retail Prices API
- **Base URL:** `https://prices.azure.com/api/retail/prices`
- **Usage:** Get pricing for VMs, storage, backup, network
- **Frequency:** Multiple calls per analysis (per VM, per service)
- **Authentication:** None (public API)
- **Filters:** Region, currency, SKU, service type

---

## Configuration Options

### User Inputs (Sidebar)
- **Region:** Primary Azure region
- **Secondary Region:** DR region
- **Currency:** USD, EUR, GBP, INR, CAD, AUD
- **Contract Duration:** Years + months
- **Storage Growth Factor:** 1.0 - 2.0
- **Backup Retention Policies:** Daily/weekly/monthly/yearly
- **Network Users:** Number of users (for Private Link calculation)

### Hardcoded Defaults
- **Private Link Usage:** 5 MB per user per hour
- **Private Link Active Period:** 70%
- **Network Margin:** 0%
- **Azure OpenAI API Version:** 2024-08-01-preview

---

## Performance Considerations

### Bottlenecks
1. **AI Extraction:** GPT-4 API call (2-5 seconds)
2. **VM Mapping:** Azure API calls per VM × 3 tiers
3. **Storage Pricing:** Azure API calls per disk configuration
4. **Network Pricing:** Azure API calls per service type

### Large BOMs (100+ VMs)
- May take 30-60 seconds total
- Progress bar shows completion percentage
- API rate limits may apply

---

## Error Handling

### Common Errors
1. **Missing Azure OpenAI credentials** - Shows warning message
2. **Invalid BOM format** - AI extractor returns None
3. **No matching Azure SKU** - Shows "NO_MATCH" in results
4. **API timeout** - Retries with exponential backoff
5. **Pricing unavailable** - Shows "N/A" in cost fields

### Data Quality Checks
- Quantity validation (skip 0 or NaN)
- RAM/Storage NaN handling
- Pricing availability flags
- Unicode normalization for VM names
