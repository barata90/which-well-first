.PHONY: install real site serve test check lint all notebooks docs validate engines sqlserver clean

install:
	pip install -e ".[dev,sqlserver,site]"

# ---- real records -----------------------------------------------------------------------------------------------------
real:           ## public files -> database -> reports and data of the site (first run downloads about 140 MB)
	python -m wims real

site: real      ## pages of the site and the README, with the numbers filled in
	python scripts/build_site.py

serve:          ## the site on http://localhost:8000
	python -m http.server -d site 8000

engines:        ## Access file and SQL Server compared with Python (needs JDK 17+, SQL Server 2022, WIMS_MSSQL_PASSWORD)
	python -m wims real --engines

# ---- checks -----------------------------------------------------------------------------------------------------------
test:           ## Python tests, then the browser code against the same database (Node 24)
	pytest
	node --test "tests/js/*.test.mjs"

check:          ## use every page in Chrome the way a visitor would
	python scripts/check_site.py

lint:
	ruff check src tests scripts

# ---- simulated field --------------------------------------------------------------------------------------------------
all:            ## generate -> build -> analyze -> figures -> dashboard -> report
	python -m wims all
	python scripts/render_simulated_field.py

notebooks:      ## execute both notebooks in place
	python scripts/build_notebooks.py

docs:           ## data dictionaries and diagrams from the schemas
	python scripts/make_docs.py

validate:       ## grade the methods on nine simulated fields (about 10 minutes)
	python scripts/validate_methods.py --seeds 1 2 3 4 5 6 7 8
	python scripts/validate_shutin.py

sqlserver:      ## the WIMS of the simulated field in SQL Server 2022 (needs WIMS_MSSQL_PASSWORD)
	python scripts/sqlserver_integration.py

clean:
	rm -rf data reports/notebook_outputs tools/access/lib
