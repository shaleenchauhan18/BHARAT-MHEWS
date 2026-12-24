from dataclasses import dataclass


@dataclass(frozen=True)
class Zone:
    id: str
    name: str
    state: str
    region: str
    lat: float
    lon: float
    elevation_m: int
    slope_deg: float
    terrain_susceptibility: float
    drainage_proximity: float
    coast_distance_km: float
    surge_exposure: float
    vegetation_index: float
    seismic_zone: str

    @property
    def is_coastal(self) -> bool:
        return self.coast_distance_km <= 10


ZONES: tuple[Zone, ...] = (
    Zone("guwahati", "Guwahati", "Assam", "Northeast", 26.14, 91.74, 55, 8, 0.50, 0.95, 400, 0.0, 0.60, "V"),
    Zone("imphal", "Imphal", "Manipur", "Northeast", 24.82, 93.94, 786, 14, 0.65, 0.70, 330, 0.0, 0.75, "V"),
    Zone("gangtok", "Gangtok", "Sikkim", "Northeast", 27.33, 88.61, 1650, 32, 0.90, 0.45, 560, 0.0, 0.80, "IV"),
    Zone("dehradun", "Dehradun", "Uttarakhand", "Himalaya", 30.32, 78.03, 640, 16, 0.60, 0.60, 1050, 0.0, 0.75, "IV"),
    Zone("joshimath", "Joshimath", "Uttarakhand", "Himalaya", 30.56, 79.56, 1875, 36, 0.95, 0.50, 1080, 0.0, 0.70, "V"),
    Zone("srinagar", "Srinagar", "Jammu & Kashmir", "Himalaya", 34.08, 74.80, 1585, 12, 0.50, 0.85, 1150, 0.0, 0.50, "V"),
    Zone("shimla", "Shimla", "Himachal Pradesh", "Himalaya", 31.10, 77.17, 2200, 32, 0.85, 0.30, 1080, 0.0, 0.85, "IV"),
    Zone("delhi", "Delhi", "Delhi", "North Plains", 28.61, 77.21, 216, 2, 0.05, 0.70, 900, 0.0, 0.20, "IV"),
    Zone("jaipur", "Jaipur", "Rajasthan", "West", 26.91, 75.79, 431, 4, 0.10, 0.40, 560, 0.0, 0.30, "II"),
    Zone("ahmedabad", "Ahmedabad", "Gujarat", "West", 23.02, 72.57, 53, 1, 0.05, 0.65, 80, 0.10, 0.20, "III"),
    Zone("bhuj", "Bhuj", "Gujarat", "West", 23.24, 69.67, 110, 3, 0.10, 0.35, 45, 0.30, 0.25, "V"),
    Zone("patna", "Patna", "Bihar", "Gangetic Plain", 25.59, 85.14, 53, 1, 0.05, 0.95, 450, 0.0, 0.25, "IV"),
    Zone("varanasi", "Varanasi", "Uttar Pradesh", "Gangetic Plain", 25.32, 82.97, 81, 1, 0.05, 0.85, 600, 0.0, 0.25, "III"),
    Zone("kolkata", "Kolkata", "West Bengal", "East Coast", 22.57, 88.36, 9, 1, 0.05, 0.90, 90, 0.50, 0.25, "III"),
    Zone("puri", "Puri", "Odisha", "East Coast", 19.81, 85.83, 5, 1, 0.05, 0.80, 1, 0.95, 0.40, "III"),
    Zone("visakhapatnam", "Visakhapatnam", "Andhra Pradesh", "East Coast", 17.69, 83.22, 45, 10, 0.35, 0.60, 2, 0.80, 0.50, "II"),
    Zone("chennai", "Chennai", "Tamil Nadu", "East Coast", 13.08, 80.27, 7, 1, 0.05, 0.85, 2, 0.80, 0.25, "III"),
    Zone("mumbai", "Mumbai", "Maharashtra", "West Coast", 19.08, 72.88, 14, 5, 0.30, 0.90, 3, 0.70, 0.35, "III"),
    Zone("nagpur", "Nagpur", "Maharashtra", "Central", 21.15, 79.09, 310, 3, 0.10, 0.50, 620, 0.0, 0.55, "II"),
    Zone("bengaluru", "Bengaluru", "Karnataka", "South Interior", 12.97, 77.59, 920, 3, 0.10, 0.55, 290, 0.0, 0.40, "II"),
    Zone("kochi", "Kochi", "Kerala", "West Coast", 9.93, 76.27, 4, 1, 0.10, 0.90, 1, 0.65, 0.45, "III"),
    Zone("wayanad", "Wayanad", "Kerala", "Western Ghats", 11.61, 76.08, 780, 28, 0.90, 0.60, 55, 0.0, 0.85, "III"),
    Zone("idukki", "Idukki", "Kerala", "Western Ghats", 9.85, 76.97, 1200, 30, 0.90, 0.55, 75, 0.0, 0.85, "III"),
    Zone("nicobar", "Car Nicobar", "Andaman & Nicobar", "Islands", 9.16, 92.82, 10, 4, 0.25, 0.40, 1, 0.90, 0.80, "V"),
)

ZONES_BY_ID = {zone.id: zone for zone in ZONES}
