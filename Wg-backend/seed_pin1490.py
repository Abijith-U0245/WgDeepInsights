"""Seed Pin 100631490 into the database."""
import psycopg2
from psycopg2.extras import RealDictCursor

DB_CONFIG = {
    "host": "localhost", "port": 5432,
    "user": "postgres", "password": "postgres123", "dbname": "wgdeepinsight",
}

conn = psycopg2.connect(**DB_CONFIG, cursor_factory=RealDictCursor)
cur  = conn.cursor()

part_no   = "100631490"
part_name = f"Pin ({part_no})"
desc      = f"Part No. {part_no} - Pins"
img       = "Part_100631490.png"

# Check if already seeded
cur.execute("SELECT id::text FROM parts WHERE description = %s OR part_name = %s", (desc, part_name))
existing = cur.fetchone()

if existing:
    part_id = existing["id"]
    print(f"Updating specs for existing part: {part_name} -> {part_id}")
    cur.execute("DELETE FROM specifications WHERE part_id = %s", (part_id,))
else:
    cur.execute(
        "INSERT INTO parts (part_name, description, reference_image, geometry_image) VALUES (%s,%s,%s,%s) RETURNING id::text",
        (part_name, desc, img, img)
    )
    part_id = cur.fetchone()["id"]
    print(f"Inserted: {part_name} -> {part_id}")

# Spec sheet: 100631490 (M631490) Pin
# Columns: part_id, parameter, expected_value, tolerance, unit, notes
specs = [
    ("Outer Diameter (ØA)",         11.979, 0.021, "mm", "11.958 - 12.000 mm (TOP camera)"),
    ("Body Length (L)",             60.65,  0.25,  "mm", "60.40 - 60.90 mm"),
    ("Cross Hole Diameter (ØD ×2)", 3.2,    0.1,   "mm", "3.10 - 3.30 mm (2 holes through)"),
    ("Hole-to-Hole Distance (C)",   54.2,   0.2,   "mm", "54.00 - 54.40 mm (center-to-center)"),
    ("Coating",                     None,   None,  "",   "Zinc phosphate / electro-zinc"),
]
for param, ev, tol, unit, notes in specs:
    cur.execute(
        "INSERT INTO specifications (part_id, parameter, expected_value, tolerance, unit, notes) VALUES (%s,%s,%s,%s,%s,%s)",
        (part_id, param, ev, tol, unit, notes)
    )
print(f"  {len(specs)} specs upserted for {part_name}.")

conn.commit()
cur.close()
conn.close()
print("Done.")
