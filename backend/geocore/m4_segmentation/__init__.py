"""Module 4 — seeded semi-automatic segmentation, geological filters, vectorisation."""

from .export import export_geojson, export_gpkg, export_mask_tif, export_shapefile_zip
from .filters import (
    band_depth_stack,
    ndvi,
    ndvi_exclusion,
    phosphate_preset,
    validate_absorption,
)
from .morphology import smooth_labels
from .random_walker import random_walker_segment
from .region_growing import grow_regions
from .seeds import Seed, SeedsByClass, Transform, parse_seed_csv, seeds_to_pixels
from .similarity import class_references, spectral_angle, weighted_distance
from .vectorize import labels_to_geojson

__all__ = [
    "Seed", "SeedsByClass", "Transform", "band_depth_stack", "class_references",
    "export_geojson", "export_gpkg", "export_mask_tif", "export_shapefile_zip",
    "grow_regions", "labels_to_geojson", "ndvi", "ndvi_exclusion", "parse_seed_csv",
    "phosphate_preset", "random_walker_segment", "seeds_to_pixels", "smooth_labels",
    "spectral_angle", "validate_absorption", "weighted_distance",
]
