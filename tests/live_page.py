"""A page's request for ``Hub.add``, as far as limited_view's rules read it, so that a fake socket gets what such a page does."""

from types import SimpleNamespace


class PageRequest(dict):
    """The request of a page on ``engine``'s site (a stand-in will do), from someone not logged in unless ``user`` and the
    ``token`` of their login are given."""

    def __init__(self, engine, user=None, token=None):
        super().__init__(user=user, token=token)
        self.app = {"engine": engine}


def site(public="read", user=None):
    """A stand-in for the engine of a site with node roles, scheduled links and an open hub, where ``user`` is logged in."""
    flags = SimpleNamespace(unseen=lambda name, nodes, kinds: dict.fromkeys(nodes, {"at": 1}))
    return SimpleNamespace(
        settings=SimpleNamespace(public=public, network_map="local", has_roles=lambda: True, monitored_ids=lambda: ["1995"]),
        auth=SimpleNamespace(user_for_token=lambda token: user if token else None),
        scheduled_links=object(), link_runner=object(), open_hubs=SimpleNamespace(warnings={}), schedule=SimpleNamespace(flags=flags))


# The request of a page that gets only what everyone does: not logged in, on a site that shows nothing without a login.
ANYONE = PageRequest(site("none"))
