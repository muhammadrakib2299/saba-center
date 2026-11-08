# Locations

What NodeMaven can target, in what spelling, and which spellings break this project's parsers.
Counts were read live on **2026-09-18** [V]. The per-country table is
[`countries-2026-09-18.csv`](countries-2026-09-18.csv).

> **Refreshed 2026-10-19** ([`DASHBOARD_REVIEW_2026-10-19.md`](DASHBOARD_REVIEW_2026-10-19.md#5-targeting-hierarchy-with-availability)):
> residential is now **197 countries, 142 high / 55 medium** (the pool moves; 2026-09-18 was
> 194, 134/60). The dashboard's `GET /api/v1/locations/dropdown/{country,region,city,isp}`
> endpoints return `{name, value, availability}` per level — the easiest source for canonical
> `value` tokens *with names and availability* (US → 51 regions, California → 195 cities / 28 ISPs).
> They are cookie-authenticated dashboard endpoints, not the public `x-api-key` API.

## Coverage

| | Residential | Mobile |
|---|---|---|
| Countries (`/locations/countries/`) | **194** | **150** |
| Availability `high` | 134 | 49 |
| Availability `medium` | 60 | 101 |
| Availability `low` | 0 | 0 |
| Only in this list | 47 | 3: Gambia `gm`, Guinea `gn`, Sudan `sd` |

- **Availability tiers** [K]: *high* = "well-stocked IP pool, suitable for most use cases at any
  scale"; *medium* = "smaller pool, targeting works, but inventory is more limited". The dashboard
  code also knows `low`. Nothing carries it today.
- "Inventory refreshes every 8 hours (3× daily)", and a listed location "may temporarily show no
  IPs available" [K]. **Availability is a tier, not a count.** Nothing in the API says how many IPs
  a country has right now.
- The help centre's table says **205 countries**, as a "May 2026 snapshot" [K]. The live API
  lists 194. Trust the API.

### The location tree (`GET /locations/all/`) [V]

| Level | Count |
|---|---|
| Countries | 194 |
| Regions | 2,276 (2,228 distinct codes) |
| Cities | 8,557 (7,831 distinct codes) |
| City→ISP links | 130,521 (27,944 distinct ISP codes) |

Shape: `[{countryCode, regions: [{regionCode, cities: [{cityCode, isps: [{ispCode}]}]}]}]`. It is
4.6 MB. There are no names and no availability, only codes.

## The countries this project registers

The live pool (`settings/geo-proxy.db`, read-only open on 2026-09-18) holds **10,500 exits in 12
countries, all Kookeey** (`gate.kookeey.info:1000`, `http`). None are NodeMaven [P]. Here is
NodeMaven's coverage of those 12, plus three more the SMS vendors sell:

| ISO | Country | Pool rows | Residential | Mobile | Regions | Cities | ISPs | ISP static stock |
|---|---|---|---|---|---|---|---|---|
| `de` | Germany | 2,000 | high | high | 23 | 206 | 271 | 617 |
| `es` | Spain | 1,500 | high | high | 27 | 322 | 419 | — |
| `ve` | Venezuela | 1,500 | high | medium | 26 | 33 | 200 | — |
| `ru` | Russia | 1,000 | high | high | 122 | 722 | 1,683 | — |
| `ua` | Ukraine | 1,000 | high | high | 41 | 224 | 1,064 | — |
| `do` | Dominican Republic | 500 | high | medium | 21 | 9 | 186 | — |
| `ee` | Estonia | 500 | high | high | 5 | 8 | 26 | — |
| `gb` | United Kingdom | 500 | high | high | 5 | 479 | 346 | 1,584 |
| `it` | Italy | 500 | high | high | 27 | 135 | 277 | 255 |
| `mx` | Mexico | 500 | high | medium | 36 | 152 | 375 | — |
| `my` | Malaysia | 500 | high | high | 17 | 40 | 97 | — |
| `pt` | Portugal | 500 | high | medium | 23 | 114 | 39 | — |
| `id` | Indonesia | — | high | high | 54 | 126 | 1,221 | — |
| `bd` | Bangladesh | — | high | medium | 15 | 22 | 1,119 | — |
| `us` | United States | — | high | high | 51 | 1,859 | 2,942 | 6,198 |

Every country in the pool has `high` residential availability on NodeMaven. Mobile is `medium` for
VE, DO, MX and PT.

## Code formats [V]

| Level | Format | Examples |
|---|---|---|
| Country | **lowercase ISO 3166-1 alpha-2** | `us`, `ve`, `gb` (**not** `uk`), `xk` (Kosovo) |
| Region | lowercase snake_case of the region **name** | `california`, `zulia`, `distrito_capital`, `st._petersburg` |
| City | lowercase snake_case of the city name | `aliso_viejo`, `barquisimeto`, `frankfurt_(oder)` |
| ISP | lowercase snake_case of the ISP name | `verizon`, `starlink`, `access_telecom_(bd)_ltd`, `andorra_telecom_s.a.u.` |
| ZIP | the postal code as text | `01013`, `10001` |
| "Random" | `country-any`. Region, city and ISP are simply omitted | — |

This project speaks **upper-case ISO** (`"IT"`) and `<dial>-<ISO>` tokens (`"39-IT"`), with
`0-ANY`/`0-ALL` meaning anywhere [P]. The conversion is:

| Project | NodeMaven username |
|---|---|
| `IT`, `39-IT` | `-country-it` |
| `GB`, `44-GB` | `-country-gb` |
| `0-ANY`, `0-ALL`, `global` | `-country-any` |

The gateway accepts `US` and `uk` at auth time, as it accepts any value, but whether they *route*
could not be tested without traffic [X]. Use the API's lowercase codes.

### Region codes are GeoIP names, with duplicates

Region codes come in more than one language for the same place [V]:

- **ES:** `andalucia` and `andalusia`; `catalunya`; `canarias` and `canary_islands`; `pais_vasco`,
  `basque_country` and `euskal_herria`; `illes_balears` and `balearic_islands`.
- **DE:** `bayern` exists and `bavaria` does **not**; `sachsen` and `saxony`; `niedersachsen` and
  `lower_saxony`; `nordrhein_westfalen` and `north_rhine_westphalia`; `hamburg` and
  `free_and_hanseatic_city_of_hamburg`.

Whether duplicates share one IP pool or split it is unknown [X]. Do not hand-type region codes;
read them from `/locations/regions/`.

## Codes that break parsers

No code at any level contains `-`, so the grammar's separator is safe [V]. Other characters are not:

| Character | ISP codes | Region codes | City codes | Breaks |
|---|---|---|---|---|
| `:` | 5 (e.g. `j:com`) | 0 | 0 | **`host:port:user:pass`**, the format `proxies._parse_line` and `registrator._parse_proxy_line` split on [P] |
| `@` | 28 (e.g. `pro@inove`) | 0 | 0 | **`user:pass@host:port`**, the format `accountswork._parse_proxy` accepts [P] |
| `/` | 130 | 1 | 1 | URL paths |
| `#` | 10 | 0 | 0 | URL fragments |
| `%` | 2 | 0 | 0 | percent-decoding |
| `?` | 1 | 0 | 0 | query strings |
| `+` | 34 | 0 | 0 | form-decoding (`+` → space) |
| `.` `(` `)` | 3,615 / 447 / 420 | 4 / 6 / 6 | 14 / 3 / 3 | harmless in the colon format; worth quoting in URLs |

No code contains a space or non-ASCII character.

**Rule for this project:** target **country only** (optionally region, taken from the API). Never
put an ISP code into a stored proxy string. If an ISP or city target is ever needed, percent-encode
the username in URL form, and check that every parser in the path agrees
(`proxies._url_from_parts` encodes; `checks._probe_url` does not [P]).

## ISP (static) locations [V]

A separate product with its own stock. It is sold per IP, not per GB. See
[`PRICING_AND_BILLING.md`](PRICING_AND_BILLING.md#isp-static-proxies).

**2026-10-19** [V]: the `/isp-proxies` → Buy new location list offers **8 countries** — United
States `us`, Hong Kong `hk`, Germany `de`, France `fr`, United Kingdom `gb`, Romania `ro`,
**Australia `au`** (new), Italy `it`. Brazil `br` and Turkey `tr` are no longer offered. (Per-IP
stock counts are not shown in the Buy-new UI.)

**2026-09-18** [V], per `/proxy-capabilities/?product=isp` (`locations[].quantity`), 9 countries:

| Country | In stock (2026-09-18) |
|---|---|
| United States `us` | 6,198 – 6,203 |
| United Kingdom `gb` | 1,584 – 1,585 |
| France `fr` | 645 – 646 |
| Germany `de` | 617 |
| Brazil `br` | 324 |
| Italy `it` | 255 |
| Hong Kong `hk` | 247 |
| Romania `ro` | 245 |
| Turkey `tr` | 166 |

The ranges are two readings a few hours apart; stock moves.

## The CSV

[`countries-2026-09-18.csv`](countries-2026-09-18.csv) has 197 rows, one per country in either list.
Columns:

| Column | Source |
|---|---|
| `code`, `name` | `/locations/countries/` |
| `residential`, `mobile` | `availability` for each `connection_type`; empty = not offered |
| `regions`, `cities`, `isps` | counted from `/locations/all/` (distinct ISP codes per country) |
| `isp_static_stock` | `/proxy-capabilities/?product=isp` → `locations[].quantity` |

To refresh it, call the three endpoints with the key and rebuild. The recipe is in
[`LIVE_PROBE_2026-09-18.md`](LIVE_PROBE_2026-09-18.md#6-the-country-csv). Name the new file with
its date and keep the old one, as the SMS vendor folders do.
