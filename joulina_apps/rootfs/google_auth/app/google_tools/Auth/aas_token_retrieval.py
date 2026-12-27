#
#  GoogleFindMyTools - A set of tools to interact with the Google Find My API
#  Copyright © 2024 Leon Böttger. All rights reserved.
#

from Auth.token_cache import get_cached_value_or_set


def _cached_aas_required():
    raise RuntimeError("AAS token must be supplied by the Home Assistant add-on flow")


def get_aas_token():
    return get_cached_value_or_set('aas_token', _cached_aas_required)


if __name__ == '__main__':
    print(get_aas_token())