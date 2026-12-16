"""Code data used by the engine. All values are defaults to be verified locally.

Sources (Indian Standards / NBC):
- NBC 2016 Part 3: minimum room sizes and heights (residential).
- IS 875 Part 1 & 2: unit weights and imposed loads.
- IS 1893 (Part 1): 2016: seismic zones and design spectrum.
- IS 456: 2000 and IS 13920: 2016: concrete design and ductile detailing.
"""

FT = 0.3048  # metres per foot

# --- NBC 2016 Part 3 minimum room sizes (area m2, least width m) -------------
ROOM_MINIMUMS = {
    "habitable_primary": (9.5, 2.4),   # at least one habitable room per dwelling
    "habitable": (7.5, 2.1),           # other habitable rooms
    "kitchen": (5.0, 1.8),
    "bath": (1.8, 1.2),                # bathroom
    "wc": (1.1, 0.9),                  # water closet
    "bath_wc": (2.8, 1.2),             # combined bath + WC
    "passage": (0.0, 1.0),             # internal corridor, residential
    "stair": (0.0, 0.9),               # stair flight width, low-rise residential
    "puja": (1.2, 1.0),                # not regulated; practical minimum
    "parking": (12.5, 2.5),            # one car bay 2.5 m x 5.0 m
    "utility": (1.5, 1.0),
    "balcony": (0.0, 0.9),
}
MIN_HABITABLE_HEIGHT_M = 2.75
MIN_BATH_HEIGHT_M = 2.2

# Room type -> NBC category used for checks
ROOM_CATEGORY = {
    "Living": "habitable", "Dining": "habitable", "Bedroom": "habitable",
    "Master bedroom": "habitable_primary", "Family lounge": "habitable",
    "Kitchen": "kitchen", "Bath": "bath_wc", "Common bath": "bath_wc",
    "Passage": "passage", "Stair": "stair", "Puja": "puja", "Parking": "parking",
    "Utility": "utility", "Balcony": "balcony", "Store": "utility", "Study": "habitable",
}
CIRCULATION = {"Living", "Dining", "Family lounge", "Passage", "Stair"}
OPEN_SPACES = {"Parking", "Balcony"}  # covered but not enclosed by walls on outside

# --- Seismic zones, IS 1893 (Part 1): 2016 Annex E (verify for exact site) ---
ZONE_FACTOR = {"II": 0.10, "III": 0.16, "IV": 0.24, "V": 0.36}
CITY_ZONE = {
    "Agartala": "V", "Ahmedabad": "III", "Amritsar": "IV", "Bengaluru": "II", "Bhopal": "II",
    "Bhubaneswar": "III", "Bhuj": "V", "Chandigarh": "IV", "Chennai": "III", "Coimbatore": "III",
    "Darbhanga": "V", "Dehradun": "IV", "Delhi": "IV", "Faridabad": "IV", "Gangtok": "IV",
    "Ghaziabad": "IV", "Goa": "III", "Gurugram": "IV", "Guwahati": "V", "Hyderabad": "II",
    "Imphal": "V", "Indore": "II", "Jaipur": "II", "Jammu": "IV", "Kanpur": "III",
    "Kochi": "III", "Kolkata": "III", "Lucknow": "III", "Ludhiana": "IV", "Madurai": "II",
    "Mangaluru": "III", "Meerut": "IV", "Mumbai": "III", "Mysuru": "II", "Nagpur": "II",
    "Noida": "IV", "Patna": "IV", "Pune": "III", "Raipur": "II", "Ranchi": "II",
    "Shillong": "V", "Shimla": "IV", "Srinagar": "V", "Surat": "III",
    "Thiruvananthapuram": "III", "Vadodara": "III", "Varanasi": "III",
    "Vijayawada": "III", "Visakhapatnam": "II",
}

# Safe bearing capacity defaults by soil (kN/m2) - replace with soil test values.
SOIL_SBC = {"soft": 100.0, "medium": 150.0, "hard": 200.0, "rock": 300.0}
# IS 1893 soil type for spectrum: I rock/hard, II medium, III soft
SOIL_SPECTRUM = {"soft": "III", "medium": "II", "hard": "I", "rock": "I"}


def spectrum_sa_g(T: float, soil: str) -> float:
    """IS 1893:2016 Fig. 2 / cl. 6.4.2 design acceleration coefficient (5% damping)."""
    s = SOIL_SPECTRUM.get(soil, "II")
    if T < 0.10:
        return 1 + 15 * T
    plateau_end = {"I": 0.40, "II": 0.55, "III": 0.67}[s]
    coef = {"I": 1.00, "II": 1.36, "III": 1.67}[s]
    if T <= plateau_end:
        return 2.5
    return coef / min(T, 4.0)  # houses never reach T > 4 s


def generic_setbacks(plot_area_m2: float) -> dict:
    """Indicative residential setbacks (m) when the user has none from their authority.

    Real values come from the city's building bye-laws and vary widely.
    """
    if plot_area_m2 <= 100:
        return {"front": 1.0, "rear": 0.6, "left": 0.0, "right": 0.0}
    if plot_area_m2 <= 250:
        return {"front": 1.5, "rear": 1.0, "left": 0.6, "right": 0.6}
    if plot_area_m2 <= 500:
        return {"front": 3.0, "rear": 1.5, "left": 1.2, "right": 1.2}
    return {"front": 4.5, "rear": 3.0, "left": 2.0, "right": 2.0}


# Loads (IS 875) in kN/m2 or kN/m3
CONCRETE_UNIT_WT = 25.0
BRICK_UNIT_WT = 20.0
FLOOR_FINISH = 1.0
PARTITION_ALLOWANCE = 1.0     # IS 875 Part 2 cl. 3.1.2 uniformly distributed partitions
ROOF_FINISH = 1.5             # waterproofing + screed
LIVE_FLOOR = 2.0              # residential floors, IS 875 Part 2 Table 1
LIVE_ROOF = 1.5               # accessible roof
LIVE_STAIR = 3.0

# Materials
FCK = 25.0    # M25 (IS 456 Table 5 minimum for moderate exposure is M25 for RCC)
FY = 500.0    # Fe500
ES = 200000.0
EC = 5000 * FCK ** 0.5  # MPa
