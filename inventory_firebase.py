"""Read-only Firebase inventory. Prints collection counts and field names, not values.
Run locally with GOOGLE_APPLICATION_CREDENTIALS set; no PostgreSQL needed.
Does not inspect Cloud Storage, Realtime Database, or other Firebase projects/databases.
"""
import json
from collections import Counter, defaultdict

import firebase_admin
from firebase_admin import auth, firestore


def main():
    app = firebase_admin.initialize_app()
    db = firestore.client(app=app)
    counts = Counter()
    fields = defaultdict(set)

    def walk(collection, pattern):
        counts[pattern] += 0
        for ref in collection.list_documents():
            snap = ref.get()
            if snap.exists:
                counts[pattern] += 1
                fields[pattern].update(snap.to_dict().keys())
            # Includes descendant collections under missing parent documents.
            for child in ref.collections():
                walk(child, pattern + '/{doc}/' + child.id)

    for collection in db.collections():
        walk(collection, collection.id)
    users = Counter()
    providers = Counter()
    for user in auth.list_users(app=app).iterate_all():
        users['total'] += 1
        users['disabled'] += int(user.disabled)
        users['without_email'] += int(not user.email)
        users['email_verified'] += int(user.email_verified)
        users['with_custom_claims'] += int(bool(user.custom_claims))
        for provider in user.provider_data:
            providers[provider.provider_id] += 1
    print(json.dumps({'firestore': {k: {'documents': counts[k], 'fields': sorted(fields[k])} for k in sorted(counts)},
                      'firebase_auth': dict(users), 'providers': dict(providers)}, indent=2))


if __name__ == '__main__':
    main()
