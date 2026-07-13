#!/bin/bash
 
# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
WHITE= '\033[0;37m'
NC='\033[0m'
 

INSTITUTION_PREFIXES="PAHMA|SFSU|CMA|FAMSF|RC|WSHS|Utah|San Diego|Stanford|AMNH|MFA|ROM|BM|LACMA|SAM|WAM|SLAM|VMFA|DIA|CIA|IMA|AAM"
 
# Accession pattern: INSTITUTION prefix + optional separator + alphanumeric ID
# Handles: i.e. PAHMA 6-19928, SFSU 106.1,2, SFSU 104.1,104.2, WSHS Ankh-Wenennefer,
#          FAMSF-2002.2, CMA 71.2254, RC 2186, Utah 2008.17.1, San Diego 2001.063.0001
ACCESSION_PATTERN="(($INSTITUTION_PREFIXES)([-. ]?[A-Za-z0-9][-A-Za-z0-9.,]*)+)"
 
# ---------------------------------------------------------------------------
scrape_url() {
    local url="$1"
    local label="$2"
    local outfile="$3"
 
    echo -e "${YELLOW}Scraping [$label]: $url${NC}"
 
    local raw
    raw=$(curl -s -L --max-time 30 \
        -H "User-Agent: Mozilla/5.0 (compatible; accession-scraper/1.0)" \
        "$url")
 
    if [[ -z "$raw" ]]; then
        echo -e "${RED}  ✗ Failed to fetch or empty response${NC}"
        touch "$outfile"
        return
    fi
 
    echo "$raw" \
        | sed 's/<[^>]*>//g' \
        | sed 's/&amp;/\&/g; s/&nbsp;/ /g; s/&#[0-9]*;//g' \
        | grep -oE "$ACCESSION_PATTERN" \
        | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' \
        | grep -v '^[[:space:]]*$' \
        | sort -u \
        > "$outfile"
 
    echo -e "${GREEN}  ✓ Found $(wc -l < "$outfile") accession number(s)${NC}"
}
 

print_list() {
    local file="$1"
    if [[ ! -s "$file" ]]; then
        echo "  (none)"
    else
        while IFS= read -r line; do echo "  $line"; done < "$file"
    fi
}
 

compare_three() {
    local sf_file="$1"
    local dr_file="$2"
    local oc_file="$3"
 
    local all_file
    all_file=$(mktemp)
    cat "$sf_file" "$dr_file" "$oc_file" | sort -u > "$all_file"
    local total
    total=$(wc -l < "$all_file")
 
    # Per-source
    echo -e "\n${GREEN}Sketchfab unique accession numbers ${NC}"
    echo "----------------------------------------"
    print_list "$sf_file"
    echo -e "\n${GREEN}Sketchfab unique = $(wc -l < "$sf_file")${NC}"
 
    echo -e "\n${GREEN}Drupal unique accession numbers ${NC}"
    echo "----------------------------------------"
    print_list "$dr_file"
    echo -e "\n${GREEN}Drupal unique = $(wc -l < "$dr_file")${NC}"
 
    echo -e "\n${GREEN}OCF unique accession numbers ${NC}"
    echo "----------------------------------------"
    print_list "$oc_file"
    echo -e "\n${GREEN}OCF unique = $(wc -l < "$oc_file")${NC}"
 
    # Combined SF + Drupal
    echo -e "\n${BLUE}Combined Sketchfab + Drupal (union)${NC}"
    echo -e "${BLUE}----------------------------------------${NC}"
    local csd; csd=$(mktemp)
    cat "$sf_file" "$dr_file" | sort -u > "$csd"
    while IFS= read -r acc; do
        local insf indr
        insf=$(grep -cxF "$acc" "$sf_file" 2>/dev/null || echo 0)
        indr=$(grep -cxF "$acc" "$dr_file" 2>/dev/null || echo 0)
        if   [[ $insf -gt 0 && $indr -gt 0 ]]; then echo "  $acc (both)"
        elif [[ $insf -gt 0 ]];                then echo "  $acc (Sketchfab only)"
        else                                        echo "  $acc (Drupal only)"; fi
    done < "$csd"; rm -f "$csd"
 
    # Combined SF + OCF
    echo -e "\n${BLUE}Combined Sketchfab + OCF (union)${NC}"
    echo -e "${BLUE}----------------------------------------${NC}"
    local cso; cso=$(mktemp)
    cat "$sf_file" "$oc_file" | sort -u > "$cso"
    while IFS= read -r acc; do
        local insf inoc
        insf=$(grep -cxF "$acc" "$sf_file" 2>/dev/null || echo 0)
        inoc=$(grep -cxF "$acc" "$oc_file" 2>/dev/null || echo 0)
        if   [[ $insf -gt 0 && $inoc -gt 0 ]]; then echo "  $acc (both)"
        elif [[ $insf -gt 0 ]];                then echo "  $acc (Sketchfab only)"
        else                                        echo "  $acc (OCF only)"; fi
    done < "$cso"; rm -f "$cso"
 
    # Missing (not on all 3)
    echo -e "\n${YELLOW}Missing models (accession numbers only):${NC}"
    echo -e "${YELLOW}----------------------------------------${NC}"
    while IFS= read -r acc; do
        local insf indr inoc present
        insf=$(grep -cxF "$acc" "$sf_file" 2>/dev/null || echo 0)
        indr=$(grep -cxF "$acc" "$dr_file" 2>/dev/null || echo 0)
        inoc=$(grep -cxF "$acc" "$oc_file" 2>/dev/null || echo 0)
        present=$(( (insf>0?1:0) + (indr>0?1:0) + (inoc>0?1:0) ))
        [[ $present -lt 3 ]] && echo "  $acc"
    done < "$all_file"
 
    # Summary
    local on_all=0
    while IFS= read -r acc; do
        local insf indr inoc
        insf=$(grep -cxF "$acc" "$sf_file" 2>/dev/null || echo 0)
        indr=$(grep -cxF "$acc" "$dr_file" 2>/dev/null || echo 0)
        inoc=$(grep -cxF "$acc" "$oc_file" 2>/dev/null || echo 0)
        [[ $insf -gt 0 && $indr -gt 0 && $inoc -gt 0 ]] && ((on_all++))
    done < "$all_file"
 
    echo ""
    echo "-------------------------------------------------------------------------------"
    echo -e "\n${GREEN}Summary:${NC}"
    echo "----------------------------------------"
    echo "On all 3 websites: $on_all models"
    echo "Missing from at least 1 website: $((total - on_all)) models"
    echo "Total unique models: $total models"
 
    rm -f "$all_file"
}
 
# ---------------------------------------------------------------------------
main() {
    echo -e "${WHITE}========================================${NC}"
    echo -e "${WHITE}   Accession Number Comparison Tool     ${NC}"
    echo -e "${WHITE}========================================${NC}\n"
 
    echo -e "${YELLOW}Enter Sketchfab URL:${NC}"
    read -rp "> " sf_url
 
    echo -e "\n${YELLOW}Enter Drupal URL:${NC}"
    read -rp "> " dr_url
 
    echo -e "\n${YELLOW}Enter OCF URL:${NC}"
    read -rp "> " oc_url
 
    local sf_file dr_file oc_file
    sf_file=$(mktemp); dr_file=$(mktemp); oc_file=$(mktemp)
 
    echo ""
    scrape_url "$sf_url" "Sketchfab" "$sf_file"
    scrape_url "$dr_url" "Drupal"    "$dr_file"
    scrape_url "$oc_url" "OCF"       "$oc_file"
 
    compare_three "$sf_file" "$dr_file" "$oc_file"
 
    rm -f "$sf_file" "$dr_file" "$oc_file"
}
 
main
