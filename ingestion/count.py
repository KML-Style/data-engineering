"""Count documents in the MongoDB collections.

Usage:
  python count.py                                         every collection and its document count
  python count.py raw_football_players                    documents in one collection
  python count.py import_tasks --field status             documents that have the field, and how many hold each value
  python count.py import_tasks --field status --value done   documents where the field has that value

Fields can be dotted to reach into nested documents, e.g. --field payload.league.id.
A number given as --value matches both the number and the same text, so
--value 2022 finds season 2022 whether it was stored as 2022 or "2022".
"""

import argparse
import json
import os

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(override=True)  # .env wins over a variable left over in the terminal

_NO_VALUE = object()  # no value given, which is not the same as a value of None


def count(db, collection, field=None, value=_NO_VALUE):
	"""Count documents in a collection.

	No field: every document. A field alone: documents that have it.
	A field and a value: documents where the field equals the value; the value
	may also be a query operator such as {"$gte": 2023}.
	"""
	if field is None:
		query = {}
	elif value is _NO_VALUE:
		query = {field: {"$exists": True}}
	else:
		query = {field: value}
	return db[collection].count_documents(query)


def count_by_value(db, collection, field, limit=20):
	"""How many documents hold each value of a field, most common first, as [(value, count), ...].

	Documents without the field are left out. limit=None returns every value.
	"""
	pipeline = [
		{"$match": {field: {"$exists": True}}},
		{"$group": {"_id": "$" + field, "count": {"$sum": 1}}},
		{"$sort": {"count": -1, "_id": 1}},
	]
	if limit:
		pipeline.append({"$limit": limit})
	return [(doc["_id"], doc["count"]) for doc in db[collection].aggregate(pipeline)]


def count_all(db):
	"""Every collection in the database with its document count, by name."""
	return {name: count(db, name) for name in sorted(db.list_collection_names())}


def value_candidates(text):
	"""The value as typed, plus its number, true/false or null reading if it has one."""
	try:
		parsed = json.loads(text)
	except ValueError:
		return [text]
	if isinstance(parsed, (dict, list)) or parsed == text:
		return [text]
	return [text, parsed]


def documents(number):
	return f"{number:,} document" + ("" if number == 1 else "s")


def show(value, width=80):
	text = repr(value)
	return text if len(text) <= width else text[: width - 3] + "..."


def main():
	parser = argparse.ArgumentParser(description="Count documents in the MongoDB collections")
	parser.add_argument("collection", nargs="?", help="collection to count; leave out to list them all")
	parser.add_argument("--field", help="count documents that have this field (dotted for nested fields)")
	parser.add_argument("--value", help="with --field: count documents where the field has this value")
	parser.add_argument("--top", type=int, default=20, help="values to list for --field (0 for all)")
	parser.add_argument(
		"--mongo-uri",
		default=os.getenv("MONGODB_URI") or os.getenv("MONGO_URI"),
		help="MongoDB URI; defaults to MONGODB_URI or MONGO_URI",
	)
	parser.add_argument(
		"--mongo-database",
		default=os.getenv("MONGODB_DATABASE") or os.getenv("MONGO_DATABASE") or "banality_bronze",
		help="MongoDB database name",
	)
	args = parser.parse_args()

	if not args.mongo_uri:
		parser.error("set MONGODB_URI or pass --mongo-uri")
	if (args.field or args.value is not None) and not args.collection:
		parser.error("--field and --value need a collection")
	if args.value is not None and not args.field:
		parser.error("--value needs --field")

	with MongoClient(args.mongo_uri) as client:
		db = client[args.mongo_database]

		if not args.collection:
			counts = count_all(db)
			if not counts:
				print(f"Database {args.mongo_database} has no collections.")
			width = max((len(name) for name in counts), default=0)
			for name, total in counts.items():
				print(f"  {name:<{width}}  {total:>10,} " + ("document" if total == 1 else "documents"))
			return

		existing = db.list_collection_names()
		if args.collection not in existing:
			parser.exit(
				1,
				f"No collection {args.collection!r} in {args.mongo_database}. "
				f"Collections: {', '.join(sorted(existing)) or 'none'}\n",
			)

		total = count(db, args.collection)
		if not args.field:
			print(f"{args.collection}: {documents(total)}")
			return

		if args.value is not None:
			matched = count(db, args.collection, args.field, {"$in": value_candidates(args.value)})
			print(f"{args.collection}: {matched:,} of {total:,} documents have {args.field} = {args.value}")
			return

		present = count(db, args.collection, args.field)
		print(f"{args.collection}: {present:,} of {total:,} documents have {args.field}")
		values = count_by_value(db, args.collection, args.field, args.top or None)
		if values:
			shown = "Most common values" if args.top and len(values) == args.top else "Values"
			print(f"{shown}:")
			for value, number in values:
				print(f"  {number:>10,}  {show(value)}")


if __name__ == "__main__":
	main()
