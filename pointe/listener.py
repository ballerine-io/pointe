"""A WebSocket on one of Pointe's listeners, closed once. A client that has sent its close frame can still be listed as
connected, while its TLS goodbye is on the way (a slow phone: up to 30 s). uvicorn's stop sends that one a second close
frame, websockets refuses it (InvalidState), and the stop ends there: every other client keeps its connection, and the
app's own shutdown does not run (uvicorn 0.54.0)."""

from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol
from websockets.protocol import State


class ClosedOnce(WebSocketsSansIOProtocol):
    def shutdown(self) -> None:
        if self.handshake_complete and not self.close_sent and self.conn.state is not State.OPEN:
            self.stop_keepalive()  # both close frames are out and the transport is closing
            return
        super().shutdown()
