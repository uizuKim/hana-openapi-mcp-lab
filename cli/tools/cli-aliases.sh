# Source in Bash or Zsh. Leave pre-existing commands and aliases untouched.
if command -v trading-openapi-symbol >/dev/null 2>&1 && ! command -v t-symbol >/dev/null 2>&1; then
    alias t-symbol='trading-openapi-symbol'
fi
if command -v trading-openapi-order-check >/dev/null 2>&1 && ! command -v t-check >/dev/null 2>&1; then
    alias t-check='trading-openapi-order-check'
fi
if command -v trading-openapi-secure >/dev/null 2>&1 && ! command -v t-secure >/dev/null 2>&1; then
    alias t-secure='trading-openapi-secure'
fi
