# Example environment for the visual tests. Copy it OUTSIDE the repository,
# fill in the placeholders, and `source` it before running the pnpm scripts.
# Never put a real password in a file that is committed.
#
#   cp web/e2e/env.example.sh ~/celmis-e2e-env.sh   # then edit the copy
#   source ~/celmis-e2e-env.sh
#
# Required.
export CELMIS_E2E_BASE_URL="http://localhost:8081"   # the address the browser opens (the Caddy port)
export CELMIS_E2E_EMAIL="CHANGE-ME@example.com"      # a superadmin of that instance, to reach every page
export CELMIS_E2E_PASSWORD="CHANGE-ME"               # read from your password manager, not typed into history

# Optional (see README.md for each).
export CELMIS_E2E_WORKSPACE="CHANGE-ME-workspace-slug"      # the workspace the pictures are taken in
export CELMIS_E2E_BASELINE_DIR="$HOME/celmis-baselines/CHANGE-ME-version"   # outside the repository
# export CELMIS_E2E_OUTPUT_DIR=...
# export CELMIS_E2E_REPORT_DIR=...
# export CELMIS_E2E_API_RPM=120
# export CELMIS_E2E_MAX_DIFF_RATIO=0.0001
