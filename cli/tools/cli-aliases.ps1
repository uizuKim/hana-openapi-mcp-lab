# Dot-source in PowerShell. Leave pre-existing commands and aliases untouched.
if ((Get-Command -Name trading-openapi-symbol -CommandType Application -ErrorAction SilentlyContinue) -and
    -not (Get-Command -Name t-symbol -ErrorAction SilentlyContinue)) {
    Set-Alias -Name t-symbol -Value trading-openapi-symbol
}
if ((Get-Command -Name trading-openapi-order-check -CommandType Application -ErrorAction SilentlyContinue) -and
    -not (Get-Command -Name t-check -ErrorAction SilentlyContinue)) {
    Set-Alias -Name t-check -Value trading-openapi-order-check
}
if ((Get-Command -Name trading-openapi-secure -CommandType Application -ErrorAction SilentlyContinue) -and
    -not (Get-Command -Name t-secure -ErrorAction SilentlyContinue)) {
    Set-Alias -Name t-secure -Value trading-openapi-secure
}
