.PHONY: demo test sanity lint mock clean
COLL=ansible_collections/flavioimbertdomingos/luna

demo:              ## the whole story in docker
	docker compose up --build --abort-on-container-exit --exit-code-from ansible

test:              ## unit tests: every module, both transports, against the mock
	ANSIBLE_COLLECTIONS_PATH=$(PWD) python -m pytest -q $(COLL)/tests/unit -p no:cacheprovider -W ignore

sanity:            ## ansible-test sanity (needs the collection at ansible_collections/<ns>/<name>)
	cd $(COLL) && ansible-test sanity --requirements --skip-test pylint

lint:
	ruff check . && ruff format --check .

mock:              ## run the mock locally on :8443 (admin / PASSWORD)
	cd mock-luna && python3 app.py

clean:
	find . -name __pycache__ -exec rm -rf {} +; rm -rf $(COLL)/tests/output
