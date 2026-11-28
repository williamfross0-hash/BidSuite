# deploy/tls

Default certificate folder for the proxy when `BIDSUITE_TLS_DIR` is not set (local builds and
tests). It stays empty: the default TLS mode, self-signed, needs no files. An installed host uses
`/etc/bidsuite/tls`, filled by the installer from the answers (design 4B, B05a).
