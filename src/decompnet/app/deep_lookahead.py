"""Small speculative local windows; publication remains on the adaptive search lane."""
from concurrent.futures import FIRST_COMPLETED, wait
from contextlib import ExitStack

from . import deep_compilation

MAXIMUM_DEPTH=8  # measured: 24 compile slots were 15% busy at a depth of two to four
PRODUCTIVE_DEPTH = 12  # still subject to the pool share and remaining trial budget


class Window:
    def __init__(self,search,agent,proj,fn,fork,*,initial_depth=3):
        self.search,self.agent,self.proj,self.fn,self.fork=search,agent,proj,fn,fork
        self.stack=ExitStack()
        self.depth=PRODUCTIVE_DEPTH if getattr(search, '_productive_windows', 0) else max(1, min(MAXIMUM_DEPTH, initial_depth))
        self.tickets=[]

    def ensure(self,sources):
        search=self.search;pool=getattr(search,'compile_pool',None)
        if not sources or self.fork:
            return
        if pool is None or not hasattr(search.net, 'compiled_ahead') or len(getattr(search, 'compiler_profiles', [])) > 1:
            if len(sources) > 1:
                search._prime_trials(self.agent, self.proj, self.fn, sources, self.fork)
            return
        ticket=getattr(search,'_ahead',{}).get(sources[0])
        if ticket is not None and not ticket.counted:return
        if self.tickets:
            useful=sum(ticket.counted for ticket in self.tickets)
            delta = 1 if useful == len(self.tickets) else -1
            self.depth = max(1, min(MAXIMUM_DEPTH, self.depth + delta))
        if getattr(search, '_productive_windows', 0):
            self.depth = PRODUCTIVE_DEPTH
            search._productive_windows -= 1
        self.stack.close();self.stack=ExitStack()
        search.check()  # Closing a window charges every discarded running compile.
        count=min(self.depth,pool.count,max(0,search.limit-search.tested))
        if not count:return
        sources=list(dict.fromkeys(sources))[:count]
        search._prime_trials(self.agent,self.proj,self.fn,sources,self.fork)
        self.stack.enter_context(deep_compilation.chunk(search,self.agent,self.proj,self.fn,sources,self.fork))
        self.tickets=list(getattr(search,"_ahead",{}).values())

    def ready_exact(self, head, eligible):
        """Use completed compile evidence only to choose the next ordinary trial."""
        tickets = getattr(self.search, '_ahead', {})
        head_ticket = tickets.get(head)
        if head_ticket is None or head_ticket.counted:
            return head
        candidates = [(source, ticket) for source, ticket in tickets.items()
                      if source in eligible and not ticket.counted]
        if not candidates:
            return head
        pending = {ticket.future for _, ticket in candidates}
        pending.add(head_ticket.future)
        while True:
            for source, ticket in candidates:
                batch = ticket.batch_judgment
                if ticket.future.done() and (ticket.exact_hint or (batch is not None and batch.clean and batch.diff.bytes_match)):
                    return source
            if head_ticket.future.done():
                return head
            pending = {future for future in pending if not future.done()}
            if not pending:
                return head
            self.search.check()
            wait(pending, timeout=.05, return_when=FIRST_COMPLETED)

    def started_siblings(self, eligible):
        """Retain work already started under this window's compile snapshots."""
        return [source for source, ticket in getattr(self.search, '_ahead', {}).items()
                if source in eligible and not ticket.counted
                and (ticket.future.running() or (ticket.future.done() and not ticket.future.cancelled()))]

    def __enter__(self):return self
    def __exit__(self,*exc):return self.stack.__exit__(*exc)
