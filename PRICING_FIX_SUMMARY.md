# Pricing Bug Fix Summary

## Problem Identified

The RI (Reserved Instance) optimization was always selecting PAYG as the cheapest option because PAYG prices were showing lower than RI prices, which should never happen.

### Root Cause

The Azure Retail Prices API returns **multiple pricing tiers** for PAYG (Pay-As-You-Go):
1. **Regular PAYG** - Standard on-demand pricing
2. **Spot** - Heavily discounted interruptible instances
3. **Low Priority** - Deprecated, similar to Spot

**The bug:** The code was randomly picking up **Spot pricing** instead of regular PAYG for some SKUs.

### Example (Standard_M32ls):

**BEFORE FIX:**
- PAYG (Spot): $430.21/month ❌ **Wrong! This is Spot pricing**
- 1Y RI: $1,338.83/month
- 3Y RI: $651.31/month
- **Result:** PAYG appears cheapest → optimization recommends PAYG only

**AFTER FIX:**
- PAYG (Regular): $2,327.97/month ✅ **Correct!**
- 1Y RI: $1,338.83/month
- 3Y RI: $651.31/month
- **Result:** 3Y RI is cheapest → optimization works correctly!

## Solution Applied

### Files Modified

1. **`vm_mapper.py`** (lines 362-399) - Fixed PAYG to exclude Spot pricing
2. **`storage_mapper.py`** (lines 860-905) - Fixed PAYG to exclude Spot + Changed RI logic

### Changes Made

#### 1. VM Pricing (vm_mapper.py)

Added filtering to **exclude Spot and Low Priority** pricing when fetching PAYG rates:

```python
# CRITICAL: Exclude Spot and Low Priority pricing for PAYG!
# We want regular on-demand pricing, not discounted spot instances
if 'spot' in sku_name_api or 'low priority' in sku_name_api:
    continue
```

Also added safety check to only set PAYG price once (prefer first regular pricing):

```python
# Only use if we don't have a price yet (prefer first regular pricing)
if result['payg'] is None:
    result['payg'] = retail_price * 730
```

#### 2. Storage Pricing (storage_mapper.py)

Changed storage pricing to use **PAYG only** (no RI discounts):

**Reason:** Azure Managed Disk Reservations are capacity-based (buy 1TB, 10TB blocks), not per-SKU. They don't map to individual disk pricing like VM RIs do.

```python
# Azure Managed Disk Reservations work differently (capacity-based, not per-SKU)
# We only use PAYG pricing for storage. Total cost = monthly PAYG × contract duration
# Set RI tiers to same as PAYG (no discounts for disk reservations)
if result['payg']:
    result['ri_1y'] = result['payg']
    result['ri_3y'] = result['payg']
```

**Storage Cost Calculation:**
- All three tiers (PAYG, 1Y RI, 3Y RI) = Same monthly PAYG price
- Total storage cost for 38 months = Monthly PAYG cost × 38

## Expected Results After Fix

### For 3 years + 2 months (38 months) contract:

**Example VM calculation (single Standard_M32ls):**

| Option | VM Calculation | VM Total Cost |
|--------|----------------|---------------|
| **3Y RI (Optimal)** | (1 × 36 × $651.31) + (2 × $2,327.97) | **$28,103.10** ✅ |
| 1Y RI | (3 × 12 × $1,338.83) + (2 × $2,327.97) | **$52,852.82** |
| PAYG only | 38 × $2,327.97 | **$88,462.86** |

**VM Savings with 3Y RI:** $60,359.76 (68% savings vs PAYG)

**Storage costs (for all VMs):**
- Monthly storage PAYG = $X (from Azure API)
- Total storage cost for 38 months = $X × 38 (same for all RI options)

**Final Total Cost:**
- Total = VM Cost (varies by RI option) + Storage Cost (PAYG × 38)

## Azure API Pricing Format (Confirmed)

| Pricing Tier | API Response | Conversion to Monthly |
|--------------|--------------|----------------------|
| **PAYG** | Hourly rate (e.g., $3.189/hour) | Multiply by 730 hours |
| **1Y RI** | Total upfront cost for 1 year (e.g., $16,066) | Divide by 12 months |
| **3Y RI** | Total upfront cost for 3 years (e.g., $23,447) | Divide by 36 months |

⚠️ **Note:** Azure API labels ALL pricing with unit "1 Hour" which is misleading! RI prices are NOT hourly rates.

## Testing

Run the Streamlit app again with the same input file. You should now see:
- ✅ RI pricing lower than PAYG (as expected)
- ✅ Optimal RI combination selected instead of PAYG
- ✅ Significant cost savings shown

## Files to Test

1. Upload your Excel BOM to the Streamlit app
2. Set contract duration to **3 years 2 months**
3. Check the "Reserved Instance Optimization" section
4. Verify that the optimal strategy is now using RIs, not PAYG

---

## Technical Details

### Why Some SKUs Worked and Others Didn't

The Azure API returns pricing in **different orders** for different SKUs:

- **D-series:** Regular PAYG returned first → code picked correct price ✅
- **M-series:** Spot pricing returned first → code picked wrong price ❌
- **E-series:** Spot pricing returned first → code picked wrong price ❌

The fix ensures we **always** exclude Spot/Low Priority pricing regardless of return order.

---

## Summary: VM vs Storage Pricing

| Component | PAYG Pricing | 1Y RI Pricing | 3Y RI Pricing | Optimization |
|-----------|--------------|---------------|---------------|--------------|
| **VMs** | Actual Azure PAYG rate (excl. Spot) | Actual Azure 1Y RI total ÷ 12 | Actual Azure 3Y RI total ÷ 36 | ✅ Yes - finds optimal RI mix |
| **Storage** | Actual Azure PAYG rate | Same as PAYG | Same as PAYG | ❌ No - uses PAYG × months |

**Why different?**
- **VM RIs**: SKU-specific, 30-60% savings, available in Azure API
- **Disk RIs**: Capacity-based (buy TB blocks), not per-SKU, can't optimize individually
