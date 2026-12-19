"""One-time/idempotent seed for SAFORA's curated destination catalogue.

Run from the project root: python seed_destinations.py
The records are written to the MongoDB database configured by MONGODB_URI.
"""
from app import create_app
from models import Destination

DESTINATIONS = [
    {"name": "Kashmir", "region": "Jammu & Kashmir", "slug": "kashmir", "category": "Mountains & lakes", "description": "Mountain landscapes, lakes and valleys.", "is_featured": True, "is_trending": True, "trend_score": 90, "display_order": 1},
    {"name": "Munnar", "region": "Kerala", "slug": "munnar", "category": "Tea gardens & nature", "description": "Tea plantations, viewpoints and misty hills.", "is_featured": True, "is_trending": True, "trend_score": 95, "display_order": 2},
    {"name": "Kochi", "region": "Kerala", "slug": "kochi", "category": "Culture & coastal life", "description": "Coastal heritage, food and culture.", "is_featured": True, "is_trending": False, "trend_score": 0, "display_order": 3},
    {"name": "Kodaikanal", "region": "Tamil Nadu", "slug": "kodaikanal", "category": "Hills & waterfalls", "description": "Lake views, forest trails and waterfalls.", "is_featured": True, "is_trending": True, "trend_score": 88, "display_order": 4},
    {"name": "Ooty", "region": "Tamil Nadu", "slug": "ooty", "category": "Nilgiris & gardens", "description": "Nilgiri scenery, gardens and heritage railways.", "is_featured": True, "is_trending": False, "trend_score": 0, "display_order": 5},
    {"name": "Manali", "region": "Himachal Pradesh", "slug": "manali", "category": "Himalayan escapes", "description": "Mountain views, valleys and outdoor adventures.", "is_featured": True, "is_trending": False, "trend_score": 0, "display_order": 6},
    {"name": "Goa", "region": "Goa", "slug": "goa", "category": "Beaches & heritage", "description": "Beaches, Portuguese heritage and coastal towns.", "is_featured": True, "is_trending": False, "trend_score": 0, "display_order": 7},
    {"name": "Jaipur", "region": "Rajasthan", "slug": "jaipur", "category": "Forts & palaces", "description": "Historic forts, palaces and colourful markets.", "is_featured": True, "is_trending": False, "trend_score": 0, "display_order": 8},
]


def main():
    app = create_app()
    with app.app_context():
        created = updated = 0
        for data in DESTINATIONS:
            item = Destination.objects(slug=data["slug"]).first()
            if item is None:
                item = Destination(**data)
                created += 1
            else:
                for key, value in data.items():
                    setattr(item, key, value)
                updated += 1
            item.save()
        print(f"Destination seed complete: {created} created, {updated} updated.")
        print("Collection: destinations")
        print(f"Database: {app.config['MONGODB_DB']}")


if __name__ == "__main__":
    main()
