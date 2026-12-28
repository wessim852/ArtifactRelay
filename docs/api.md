# Public HTTP contract

Use HTTP/1.1 on the local NGINX listener. The sole retrieval operation is
`GET /artifacts/{digest}`. Supply the 64 lowercase hexadecimal characters
of the SHA-256 of the exact file bytes. Identifiers come from an external
manifest. The API has no discovery, upload, partial retrieval or refresh
operation. The internal health and metrics paths are private.

A successful response is `200 OK` with `Content-Type: application/octet-stream`,
exact `Content-Length` from 0 through 1,048,576, and `Cache-Control: no-store`.
The body is the complete verified artifact. A zero-byte file is valid.
The HTTP cache directive leaves the gateway's Redis cache active. Clients
should check status, length and digest before using the file.

## Errors

Application and generated proxy errors use `application/json`, a single
`error` field and `Cache-Control: no-store` when headers can be sent.
For example, a cache miss with a refused origin connection returns
`{"error":"origin_failure"}`. HEAD errors omit both body and Content-Length.

| Status | Code | Condition |
| --- | --- | --- |
| 413 | `request_body_not_allowed` | Positive Content-Length or transfer encoding reaches the body guard. The connection closes. |
| 400 | `invalid_request_target` | Absolute-form target, query including a bare question mark, escaped path, dot segment, repeated slash or extra artifact segment |
| 404 | `route_not_found` | Unknown route, including bare `/artifacts` |
| 405 | `method_not_allowed` | Method other than GET on a single artifact route. Includes `Allow: GET`. |
| 400 | `invalid_digest` | Empty, malformed, uppercase or wrong-length digest |
| 400 | `unsupported_request_feature` | Range, If-Range, If-Match, If-None-Match, If-Modified-Since or If-Unmodified-Since |
| 404 | `artifact_not_found` | Origin confirms absence |
| 502 | `origin_failure` | Origin transport, framing, protocol or unexpected status failure |
| 502 | `origin_invalid_artifact` | Oversized or digest-mismatched origin candidate |
| 503 | `overloaded` | Gateway request, shared-work or origin capacity exhausted |
| 503 | `gateway_draining` | Gateway has stopped admitting work |
| 503 | `proxy_unavailable` | Proxy capacity, no available peer, connect failure or recognized upstream protocol failure |
| 504 | `retrieval_timeout` | Gateway retrieval deadline expires |
| 504 | `proxy_timeout` | Proxy-generated upstream timeout |
| 500 | `internal_error` | Unexpected gateway failure before commitment |

The first six rows follow the validation order after native parsing.
Invalid requests start no retrieval. Gateway errors pass through the proxy.
Once the response is committed, a transfer failure can leave a partial body
with the original status. A disconnected client may receive no response.
Neither the proxy nor the gateway automatically replays the request.

## Parser boundaries

The stock parsers can close a connection or return native 400, 414 or 431
with different headers or a non-JSON body. The pinned Go server targets
8,192 header bytes with read-ahead. In the measured mixed-header cases
12,288 bytes reached Go validation and 16,384 returned native 431. NGINX's
1 KiB initial and 8 KiB large buffers passed the 8,192-byte case and rejected
12,288 with 400. These are observations for the tested layouts. An incomplete
header can time out without a response.

NGINX rejects conflicting Content-Length and chunked framing before the
application body guard. The approved legacy HTTP/0.9 fallback can pass a
malformed upstream status line that the client rejects. See the [proxy contract](proxy.md#native-http-allowances)
for the fresh and pipelined cases and the [gateway guide](private-gateway.md)
for direct behavior.
