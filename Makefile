.PHONY: verify test relay-test relay-dev relay-deploy art-validate art-quote art-build godot-check godot-smoke dual

GODOT ?= godot

verify:
	python3 solver/clue_matrix_solver.py
	python3 -m pytest tests/ -q

test: verify relay-test godot-smoke

relay-test:
	cd relay && node --test

relay-dev:
	python3 relay/local_dev_relay.py --port 8765

relay-deploy:
	cd relay && npx wrangler deploy

art-validate:
	python3 art_pipeline/generate_ideogram_assets.py --validate-only

art-quote:
	python3 art_pipeline/generate_ideogram_assets.py --dry-run

art-build:
	python3 art_pipeline/generate_ideogram_assets.py

godot-check:
	$(GODOT) --headless --path . --import
	$(GODOT) --headless --path . --quit

godot-smoke:
	$(GODOT) --headless --path . --import
	$(GODOT) --headless --path . res://tests/godot/smoke_test.tscn

dual:
	./scripts/launch_dual_test.sh
