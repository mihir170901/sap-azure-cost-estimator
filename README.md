# SAP to Azure Cost Estimator

Simple web interface for SAP to Azure migration cost estimation.

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Run app
streamlit run app.py
```

## Usage

1. Enter your OpenAI API key in the sidebar
2. Upload your Excel BOM file
3. Click "Process File"
4. View results and download CSVs

That's it!

## What it does

1. **AI Extraction**: Uses GPT-4 to extract infrastructure data from any Excel format
2. **VM Mapping**: Maps VMs to Azure SKUs with pricing
3. **Storage Mapping**: Maps storage with cost optimization
4. **Results**: Shows total costs and downloadable CSVs
