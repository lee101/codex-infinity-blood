BLOOD ?= blood
CODEX_RS ?= ../codex-infinity/codex-rs
RUST2BLOOD ?= ../rust2blood/target/release/rust2blood

.PHONY: all generate check test bench clean
all: cib
cib: package.blood main.blood generated.blood
	$(BLOOD) build -o cib

generate:
	python3 tools/generate.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/parity.py "$(CODEX_RS)"
check:
	$(BLOOD) check
test: cib
	$(BLOOD) test
	python3 tests/cli.py
clean:
	rm -f cib

bench:
	@BLOOD="$(BLOOD)" python3 tools/bench.py
