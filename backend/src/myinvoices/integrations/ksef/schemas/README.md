# Official KSeF schemas (vendored, unmodified)

Downloaded on 2026-12-01 from the Ministry of Finance (`crd.gov.pl`). Public official files, kept verbatim so
invoice XML can be validated offline. Do not edit them; replace them when the Ministry publishes a new version.

| File | Source |
|---|---|
| `schemat_FA3_v1-0E.xsd` | `https://crd.gov.pl/wzor/2025/06/25/13775/schemat.xsd` (namespace `http://crd.gov.pl/wzor/2025/06/25/13775/`) |
| `StrukturyDanych_v10-0E.xsd` | `http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2022/01/05/eD/DefinicjeTypy/StrukturyDanych_v10-0E.xsd` |
| `ElementarneTypyDanych_v10-0E.xsd` | same directory |
| `KodyKrajow_v10-0E.xsd` | same directory |

SHA-256 at download time:

```
b646b6b525f51adf1bb2545f111fc8ca6e7aa6dd2f98948f1667d3695c06d958  schemat_FA3_v1-0E.xsd
1137ce6e3c11c2b9ef3f05e4e72d6dcd6b4fa94908ea558f2ba15de0259bb2aa  StrukturyDanych_v10-0E.xsd
8a531cb181d3e298d11b28766655ae91fee2d7851440095932ffc82137ed2be1  ElementarneTypyDanych_v10-0E.xsd
1d41a1b3184188f2d20a51d3afde26204dda182ec5dacf018204dcc9870dc644  KodyKrajow_v10-0E.xsd
```

The FA(3) schema imports the base types by absolute `crd.gov.pl` URLs; `xsd.py` resolves them to the local copies.
