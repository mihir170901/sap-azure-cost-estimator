"""
AI-Powered Infrastructure Data Extractor
Uses Azure OpenAI GPT-4 to intelligently extract infrastructure data from ANY Excel format
"""

import pandas as pd
import json
import os
from openai import AzureOpenAI
from typing import Optional, Dict, List
from dotenv import load_dotenv
import sys

# Load environment variables from .env file
load_dotenv()

class AIInfrastructureExtractor:
    """
    AI-powered extractor that uses Azure OpenAI GPT-4 to intelligently understand
    and extract infrastructure data from any Excel format.
    """

    def __init__(self, api_key: Optional[str] = None, endpoint: Optional[str] = None,
                 deployment: Optional[str] = None, api_version: Optional[str] = None):
        """
        Initialize the AI extractor.

        Args:
            api_key: Azure OpenAI API key (if None, reads from AZURE_OPENAI_API_KEY env var)
            endpoint: Azure OpenAI endpoint (if None, reads from AZURE_OPENAI_ENDPOINT env var)
            deployment: Azure OpenAI deployment name (if None, reads from AZURE_OPENAI_DEPLOYMENT env var)
            api_version: Azure OpenAI API version (if None, reads from AZURE_OPENAI_API_VERSION env var)
        """
        self.api_key = api_key or os.getenv("AZURE_OPENAI_API_KEY")
        self.endpoint = endpoint or os.getenv("AZURE_OPENAI_ENDPOINT")
        self.deployment = deployment or os.getenv("AZURE_OPENAI_DEPLOYMENT")
        self.api_version = api_version or os.getenv("AZURE_OPENAI_API_VERSION", "2024-08-01-preview")

        if not self.api_key:
            raise ValueError(
                "Azure OpenAI API key required. Set AZURE_OPENAI_API_KEY environment variable "
                "or pass api_key parameter."
            )
        if not self.endpoint:
            raise ValueError(
                "Azure OpenAI endpoint required. Set AZURE_OPENAI_ENDPOINT environment variable "
                "or pass endpoint parameter."
            )
        if not self.deployment:
            raise ValueError(
                "Azure OpenAI deployment required. Set AZURE_OPENAI_DEPLOYMENT environment variable "
                "or pass deployment parameter."
            )

        self.client = AzureOpenAI(
            api_key=self.api_key,
            azure_endpoint=self.endpoint,
            api_version=self.api_version
        )
        self.model = self.deployment  # Use deployment name as model
        
        # Target fields we want to extract
        self.target_fields = [
            "VM Name",
            "CPU (cores/vCPU)",
            "RAM (GB)",
            "Disk (GB)",
            "Operating System",
            "Database Name / Type",
            "Environment (Dev/UAT/Prod)",
            "Quantity"
        ]
    
    def read_excel_preview(self, excel_path: str, sheet_name=None, preview_rows: int = 100) -> Dict:
        """
        Read Excel file and prepare preview for AI analysis.
        Reads raw data without assuming header position.
        """
        print(f"\n{'='*60}")
        print(f"📂 AI-Powered Infrastructure Data Extractor")
        print(f"{'='*60}")
        print(f"Input file: {excel_path}")
        
        # Get all sheets
        xl_file = pd.ExcelFile(excel_path)
        print(f"📋 Found {len(xl_file.sheet_names)} sheet(s): {xl_file.sheet_names}")
        
        # If no sheet specified, use first one (AI will analyze it)
        if sheet_name is None:
            sheet_name = xl_file.sheet_names[0]
            print(f"✓ Using sheet: '{sheet_name}'")
        
        # Read raw data without any header assumption
        print(f"✓ Reading first {preview_rows} rows (raw data, no header assumption)...")
        df_raw = pd.read_excel(excel_path, sheet_name=sheet_name, header=None, nrows=preview_rows)
        
        print(f"✓ Data dimensions: {len(df_raw)} rows × {len(df_raw.columns)} columns")
        
        return {
            'file_path': excel_path,
            'sheet_name': sheet_name,
            'all_sheets': xl_file.sheet_names,
            'raw_data': df_raw,
            'total_rows': len(df_raw),
            'total_columns': len(df_raw.columns)
        }
    
    def create_extraction_prompt(self, preview_data: Dict) -> str:
        """
        Create a prompt for GPT-4 to analyze and extract data.
        Now sends raw data and lets AI figure out where headers are.
        """
        # Get raw data
        df_raw = preview_data['raw_data']
        
        # Convert to a clean string representation showing row numbers
        data_preview = []
        for idx, row in df_raw.iterrows():
            row_str = f"Row {idx}: " + " | ".join([str(val) if pd.notna(val) else "EMPTY" for val in row])
            data_preview.append(row_str)
        
        data_text = "\n".join(data_preview[:100])  # Show first 100 rows
        
        prompt = f"""You are an expert at analyzing infrastructure data from Excel files. Your task is to extract infrastructure information from the provided Excel data.

**Target Information to Extract:**
1. VM Name (server name, hostname, machine name, component name, etc.)
2. CPU (cores/vCPU) - number of CPU cores or vCPUs
3. RAM (GB) - memory in GB (keep original units if specified)
4. Disk (GB) - storage/disk size in GB (keep original units if specified)
5. Operating System (Windows, Linux, SLES, RHEL, etc.)
6. Database Name / Type (Oracle, SQL Server, MaxDB, HANA, etc.)
7. Environment - Extract exact value as-is (e.g., DEV, QA, FIT, UAT, Prod, DR, Production, Development, Test, etc.)
8. Quantity - number of VMs of this type (if not present, default to 1)

**Excel File Information:**
File: {preview_data['file_path']}
Sheet: {preview_data['sheet_name']}
Total rows in preview: {preview_data['total_rows']}
Total columns: {preview_data['total_columns']}
Available sheets: {preview_data['all_sheets']}

**Raw Data (First 100 rows):**
{data_text}

**Your Task:**
1. **FIND THE HEADER ROW** - Identify which row number contains the column headers
   - Look for rows with text like "Server", "VM", "CPU", "Memory", "Storage", etc.
   - Headers are usually text descriptions, not data values
   - There might be title rows, empty rows, or metadata before the actual headers

2. **IDENTIFY COLUMNS** - Map each column to our target fields
   - Look at both the header name AND the data below it
   - Some columns might have generic names like "Column 1" but contain server names
   - Use the actual data values to understand what each column represents

3. **EXTRACT SAMPLE DATA** - Extract first 5 data rows (rows AFTER the header)

4. **HANDLE EDGE CASES:**
   - If no clear header found, use column position numbers
   - If data is mixed (e.g., VM Name and Type in same column), extract what you can
   - Keep environment values as-is from the source (e.g., DEV, QA, FIT, UAT, Prod, DR, etc.)

**Output Format (JSON):**
{{
    "analysis": {{
        "header_row_number": <actual row number where headers are, e.g., 0, 1, 2, 5, 10, etc.>,
        "data_starts_at_row": <row number where actual data starts>,
        "confidence": "<high/medium/low>",
        "reasoning": "<detailed explanation of how you identified the header row and columns>"
    }},
    "column_mappings": {{
        "VM Name": <column number (0-based) or null>,
        "CPU": <column number or null>,
        "RAM": <column number or null>,
        "Disk": <column number or null>,
        "Operating System": <column number or null>,
        "Database": <column number or null>,
        "Environment": <column number or null>,
        "Quantity": <column number or null>
    }},
    "column_descriptions": {{
        "0": "<what this column contains>",
        "1": "<what this column contains>",
        ...
    }},
    "extraction_notes": "<any important observations about the data structure>",
    "sample_data": [
        {{
            "VM Name": "value or null",
            "CPU (cores/vCPU)": "value or null",
            "RAM (GB)": "value or null",
            "Disk (GB)": "value or null",
            "Operating System": "value or null",
            "Database Name / Type": "value or null",
            "Environment (Dev/UAT/Prod)": "value or null",
            "Quantity": "value or 1"
        }}
        // Include first 5 extracted data records
    ]
}}

**Critical Instructions:**
- Look at ALL rows provided, not just the first 3
- Headers can be at ANY row (0, 1, 2, 5, 10, 15, etc.)
- Use row numbers (0-based) and column numbers (0-based) in your response
- If you see "Unnamed" or generic headers, analyze the DATA to understand the column
- Handle numbers with commas (e.g., "1,597" should be "1597")
- Return valid JSON only, no markdown formatting
"""
        return prompt
    
    def call_gpt_for_analysis(self, prompt: str) -> Dict:
        """
        Call GPT-4 to analyze the Excel data.
        """
        print("\n🤖 Sending data to GPT-4 for analysis...")
        
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "You are an expert data extraction specialist focused on infrastructure data. You analyze Excel files and extract structured information with high accuracy."
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                temperature=0.1,  # Low temperature for consistent extraction
                response_format={"type": "json_object"}  # Ensure JSON response
            )
            
            result = json.loads(response.choices[0].message.content)
            print("✅ Analysis complete!")
            
            return result
            
        except Exception as e:
            print(f"❌ Error calling GPT-4: {str(e)}")
            raise
    
    def extract_full_data(self, excel_path: str, analysis: Dict, sheet_name: str) -> pd.DataFrame:
        """
        Extract full dataset based on AI analysis.
        """
        print("\n⚙️ Extracting full dataset based on AI analysis...")
        
        # Get AI's findings
        header_row = analysis['analysis']['header_row_number']
        data_starts_at = analysis['analysis'].get('data_starts_at_row', header_row + 1)
        column_mappings = analysis['column_mappings']
        
        print(f"✓ Header at row: {header_row}")
        print(f"✓ Data starts at row: {data_starts_at}")
        print(f"✓ Column mappings identified:")
        for target, col_num in column_mappings.items():
            if col_num is not None:
                print(f"  • {target} ← Column {col_num}")
        
        # Read full dataset with correct header
        df = pd.read_excel(excel_path, sheet_name=sheet_name, header=header_row)
        
        # If data doesn't start immediately after header, skip rows
        if data_starts_at > header_row + 1:
            rows_to_skip = data_starts_at - header_row - 1
            df = df.iloc[rows_to_skip:]
        
        print(f"✓ Loaded {len(df)} total rows")
        
        # Get actual column names/positions
        col_list = list(df.columns)
        
        # Extract and map columns
        output_data = []
        
        for idx, row in df.iterrows():
            record = {}
            
            # Map each field using column numbers
            for target_field in self.target_fields:
                # Find the mapping key
                mapping_key = None
                for key in column_mappings.keys():
                    if target_field.startswith(key) or key in target_field:
                        mapping_key = key
                        break
                
                if mapping_key and column_mappings[mapping_key] is not None:
                    col_num = column_mappings[mapping_key]
                    
                    # Get value by column position
                    if col_num < len(col_list):
                        col_name = col_list[col_num]
                        value = row[col_name]
                        
                        # Clean the value
                        if pd.notna(value):
                            value_str = str(value).strip()
                            # Remove commas from numbers
                            if mapping_key in ['CPU', 'RAM', 'Disk', 'Quantity']:
                                value_str = value_str.replace(',', '')
                            # Filter out noise
                            if value_str.lower() in ['nan', 'none', 'null', 'n/a', 'na', '-', '', 'not available', 'empty']:
                                value_str = None
                            record[target_field] = value_str
                        else:
                            record[target_field] = None
                    else:
                        record[target_field] = None
                else:
                    record[target_field] = None

            output_data.append(record)
        
        # Create DataFrame
        output_df = pd.DataFrame(output_data)

        # Remove completely empty rows
        output_df = output_df.dropna(how='all')

        # Default Quantity to 1 if not present or None
        if 'Quantity' in output_df.columns:
            output_df['Quantity'] = output_df['Quantity'].fillna('1')
            # Replace empty strings with 1
            output_df['Quantity'] = output_df['Quantity'].replace('', '1')
        else:
            output_df['Quantity'] = '1'

        print(f"✓ Extracted {len(output_df)} valid records")

        return output_df
    
    def normalize_environment(self, value: str) -> str:
        """Normalize environment values."""
        if not value:
            return None
        
        value_lower = value.lower()
        
        if any(x in value_lower for x in ['prd', 'prod', 'production', 'live', 'p']):
            return 'Production'
        elif any(x in value_lower for x in ['dev', 'develop', 'development', 'd']):
            return 'Development'
        elif any(x in value_lower for x in ['qas', 'qlt', 'uat', 'test', 'testing', 'qa', 'stage', 'staging']):
            return 'UAT'
        else:
            return value.title()
    
    def extract(self, excel_path: str, output_csv: str = 'extracted_infrastructure.csv', 
                sheet_name: str = None) -> pd.DataFrame:
        """
        Main extraction method - fully AI-powered.
        
        Args:
            excel_path: Path to Excel file
            output_csv: Output CSV path
            sheet_name: Specific sheet name (None for auto-detect)
        
        Returns:
            DataFrame with extracted data
        """
        try:
            # Step 1: Read Excel preview
            preview_data = self.read_excel_preview(excel_path, sheet_name)
            
            # Step 2: Create prompt for AI
            prompt = self.create_extraction_prompt(preview_data)
            
            # Step 3: Get AI analysis
            analysis = self.call_gpt_for_analysis(prompt)
            
            # Step 4: Display AI insights
            print(f"\n{'='*60}")
            print(f"🧠 AI Analysis Results")
            print(f"{'='*60}")
            print(f"Confidence: {analysis['analysis']['confidence']}")
            print(f"Reasoning: {analysis['analysis']['reasoning']}")
            print(f"\nExtraction Notes: {analysis['extraction_notes']}")
            
            # Step 5: Extract full dataset
            result_df = self.extract_full_data(
                excel_path, 
                analysis, 
                preview_data['sheet_name']
            )
            
            # Step 6: Save to CSV
            result_df.to_csv(output_csv, index=False, encoding='utf-8-sig')
            
            # Step 7: Display results
            print(f"\n{'='*60}")
            print(f"✅ SUCCESS! Data extracted to: {output_csv}")
            print(f"{'='*60}")
            print(f"📊 Output Statistics:")
            print(f"   Total records: {len(result_df)}")
            print(f"   Fields extracted:")
            for col in result_df.columns:
                count = result_df[col].notna().sum()
                percentage = (count / len(result_df) * 100) if len(result_df) > 0 else 0
                print(f"     • {col}: {count}/{len(result_df)} ({percentage:.1f}%)")
            
            print(f"\n📋 Preview (first 5 rows):")
            print(result_df.head(5).to_string(index=False))
            
            return result_df
            
        except Exception as e:
            print(f"\n❌ Error: {str(e)}")
            import traceback
            traceback.print_exc()
            return None


# Simple usage
if __name__ == "__main__":
    # ============================================
    # CONFIGURATION
    # ============================================
    
    # API key will be automatically loaded from .env file
    # Create a .env file in the same directory with:
    # OPENAI_API_KEY=sk-your-key-here
    
    # Input/Output files
    input_file = 'Hilton BOM.xlsx'  # <-- Change this
    output_file = 'extracted_infrastructure_Hilton.csv'
    
    # Verify API key is loaded
    if not os.getenv("OPENAI_API_KEY"):
        print("❌ ERROR: OPENAI_API_KEY not found!")
        print("\n📝 Please create a .env file with:")
        print("   OPENAI_API_KEY=sk-your-key-here")
        sys.exit(1)
    
    # Initialize AI extractor
    print("🚀 Initializing AI-Powered Extractor...")
    print(f"✓ API Key loaded from .env file")
    
    extractor = AIInfrastructureExtractor(
        model="gpt-4o"  # or "gpt-4-turbo" or "gpt-4"
    )
    
    # Extract data (fully automatic)
    result = extractor.extract(
        excel_path=input_file,
        output_csv=output_file
    )
    
    if result is not None:
        print("\n✨ Extraction completed successfully!")
        print(f"\n💰 Estimated cost: $0.01-0.05 per file")
    else:
        print("\n⚠️ Extraction failed. Please check the errors above.")