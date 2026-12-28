"""Nodes that fail on cue: the tests' own adapter for ``asl_rm.node_io``, in front of another that answers the rest.

A test puts it in the engine's place for nodes, with the demo's behind it::

    engine.node_io = nodes = ScriptedNodes(engine.node_io)
    nodes.silent = {HUB}                                      # it doesn't answer, and gets no command
    nodes.on_send = lambda command, local: "Error: try later"  # refused, and not carried out
    nodes.slow[HUB] = asyncio.Event()                         # nothing comes back until the test sets it
    nodes.stop_after(1)                                       # one more command, and then no answer from any node
"""

from asl_rm.ami import AmiError, AmiNotSent
from asl_rm.node_io import NodeIO, offline

UNANSWERED = "Asterisk manager is not answering"


class ScriptedNodes:
    """``sent`` has every command that reached a node, in order, without its ``rpt cmd`` and without the questions about
    links (``rpt lstats``), which pass every fault but silence and slowness."""

    def __init__(self, nodes: NodeIO):
        self.nodes = nodes
        self.sent: list[str] = []
        self.silent: set[str] = set()
        self.slow = {}  # by node: the Event its reads and commands wait for
        # What a read shows instead, from (node, the snapshot).
        self.on_read = None
        # The answer to a command (command, local) that isn't carried out, None to carry it out. It may raise instead.
        self.on_send = None
        self._left = None  # commands still taken, after ``stop_after``
        self._carries_out, self._error = False, None

    def stop_after(self, count, *, carried_out=False, error=None):
        """Take ``count`` more commands. The next is sent and gets no answer, though with ``carried_out`` it takes effect,
        and from then on every node is silent, until ``answer_again``.

        ``error`` is raised instead of no answer, and the nodes go on: asyncio.CancelledError is the dashboard stopping."""
        self._left, self._carries_out, self._error = count, carried_out, error

    def answer_again(self):
        self._left = None

    def _is_silent(self, node):
        return node in self.silent or (self._left is not None and self._left < 0)

    async def _wait(self, node):
        if node in self.slow:
            await self.slow[node].wait()

    async def read(self, node):
        await self._wait(node)
        if self._is_silent(node):
            return offline(node, node, UNANSWERED)
        snapshot = await self.nodes.read(node)
        return self.on_read(node, snapshot) if self.on_read else snapshot

    async def read_voter(self, node):
        await self._wait(node)
        if self._is_silent(node):
            return {"node": node, "voted": None, "clients": [], "error": "voter status unavailable"}
        return await self.nodes.read_voter(node)

    async def send(self, command, local):
        await self._wait(local)
        if self._is_silent(local):
            raise AmiNotSent(UNANSWERED)
        if command.startswith("rpt lstats "):
            return await self.nodes.send(command, local)
        self.sent.append(command.removeprefix("rpt cmd "))
        if self._left is not None:
            self._left -= 1
            if self._left < 0:
                return await self._stop(command, local)
        reply = self.on_send(command, local) if self.on_send else None
        return await self.nodes.send(command, local) if reply is None else reply

    async def _stop(self, command, local):
        if self._carries_out:
            await self.nodes.send(command, local)
        if self._error is not None:
            self.answer_again()
            raise self._error
        raise AmiError("AMI connection dropped")
