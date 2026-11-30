# API fixtures

Real responses of the local backend (`uvicorn app.main:app` on 127.0.0.1:8090, DB loaded from
`data/samples/*` of 2026-11-29 through `scraper.parsers.pipeline.process_file`), saved byte for
byte. `APIFixtureDecodingTests` decodes them with the app's own `JSONDecoder.eifoZol()`.

The token in `auth_device.json` is a placeholder, not a real signed token.
Regenerate after any change to the API JSON (docs/contracts.md section 5).
