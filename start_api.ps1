# Starts the API with the Python on PATH, from the repository root.
# It binds to loopback by default (the dashboard and its dev proxy use 127.0.0.1:8000);
# pass -BindHost 0.0.0.0 only if you really want it reachable from other machines.
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000
)

Set-Location -LiteralPath $PSScriptRoot
python -m uvicorn scripts.api.main:app --host $BindHost --port $Port
