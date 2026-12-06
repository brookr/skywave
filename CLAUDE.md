# Skywave

Read README.md first: it explains the single-source layout and what `tools/check.py` enforces (the rules live in the Open Crate format, SPEC.md: https://github.com/opencrates/format).

Rules for any change:
- Words: a grown-up makes the crate (orders, prints, packs); the kid builds what's in it; someone designs a
  crate. Don't use "make" for anything else on the pages (a test checks).
- Change facts in `kit/` (parts, features, missions and guide steps), never in generated output (`site/dist`).
- When code delivers a feature, add its id to the mission module's MANIFEST and move it from `planned` to `built`
  in `kit/features.yaml` in the same commit. When a guide step's "check it works" can be tested in software,
  add a bench test and name it in the step's `bench:` field.
- Don't write guide steps from memory of a product's manual. If a step isn't confirmed on a real build,
  put what's unconfirmed in its `verify:` field.
- Validate every change before handing it to a person (see README "Validation"): sync check, pytest with
  coverage, `npm run e2e`, mutation testing on the modules you touched (`uv run python tools/mutation.py <module>`),
  and an independent review: a fresh reviewer agent and Codex (`codex exec -m gpt-6.2-astra -s read-only`), each
  given the code, not your conclusions. Fix what they confirm, add a test for each bug, then hand over.
- Tests assert what the code should do, using outside answers (published sky times, NWS charts), not numbers
  copied from the code's own output.
- No family's location, names or contact details in the repo. The demo location is downtown Kansas City.
- Nothing in the app sends data off the device unless a grown-up turned on that Share-with-science network.
