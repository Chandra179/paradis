//! In-memory anchors for evidence in a particular PDF extraction.
#![cfg_attr(test, allow(clippy::unwrap_used, clippy::expect_used))]

use sha2::{Digest, Sha256};
use std::fmt;

/// SHA-256 fingerprint of the original, unmodified document bytes.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct SourceId([u8; 32]);

impl SourceId {
    /// Fingerprint the full PDF, independent of its path or display name.
    pub fn from_bytes(bytes: &[u8]) -> Self {
        Self(Sha256::digest(bytes).into())
    }

    /// Return the raw digest for storage.
    pub fn as_bytes(&self) -> &[u8; 32] {
        &self.0
    }
}

/// Snapshot number assigned by the extractor, unique within a source.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct ExtractionVersion(pub u64);

/// Zero-based physical page index, independent of printed labels.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct PageIndex(u32);

impl PageIndex {
    /// Reject indices outside the source's page count.
    pub fn new(index: u32, page_count: u32) -> Result<Self, AnchorError> {
        if index >= page_count {
            return Err(AnchorError::InvalidPage { index, page_count });
        }
        Ok(Self(index))
    }

    /// Return the zero-based index.
    pub fn get(self) -> u32 {
        self.0
    }
}

/// A location pinned to one extraction of one document.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SourceRegion {
    /// Original PDF fingerprint.
    pub source: SourceId,
    /// Extraction snapshot.
    pub version: ExtractionVersion,
    /// Physical page within this source.
    pub page: PageIndex,
    /// Visible area on the displayed page.
    pub bounds: BoundingBox,
}

/// Invalid page or rectangle supplied by an extractor.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum AnchorError {
    /// The source has no such page.
    InvalidPage {
        /// Requested index.
        index: u32,
        /// Number of pages in the source.
        page_count: u32,
    },
    /// Empty, inverted or non-finite rectangle.
    InvalidRectangle([f64; 4]),
    /// Coordinates outside the visible page.
    OutsidePage([f64; 4]),
}

impl fmt::Display for AnchorError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidPage { index, page_count } => {
                write!(f, "page index {index} outside 0..{page_count}")
            }
            Self::InvalidRectangle(coords) => write!(f, "invalid rectangle {coords:?}"),
            Self::OutsidePage(coords) => write!(f, "rectangle {coords:?} outside visible page"),
        }
    }
}

impl std::error::Error for AnchorError {}

fn validate_rectangle(coords: [f64; 4]) -> Result<(), AnchorError> {
    let [left, top, right, bottom] = coords;
    let width = right - left;
    let height = bottom - top;
    if !width.is_finite() || !height.is_finite() || width <= 0. || height <= 0. {
        return Err(AnchorError::InvalidRectangle(coords));
    }
    Ok(())
}

/// Nonempty normalized rectangle in displayed page coordinates.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct BoundingBox([f64; 4]);

impl BoundingBox {
    /// Validate [left, top, right, bottom] in the unit square, origin at top left.
    pub fn new(coords: [f64; 4]) -> Result<Self, AnchorError> {
        validate_rectangle(coords)?;
        if coords.iter().any(|v| !(0.0..=1.0).contains(v)) {
            return Err(AnchorError::OutsidePage(coords));
        }
        Ok(Self(coords))
    }

    /// Return [left, top, right, bottom] as fractions of displayed dimensions.
    pub fn coordinates(self) -> [f64; 4] {
        self.0
    }
}

/// Clockwise rotation from extraction coordinates to the displayed page.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Rotation {
    /// No rotation.
    Zero,
    /// Quarter turn.
    Clockwise90,
    /// Half turn.
    Clockwise180,
    /// Three quarter turns.
    Clockwise270,
}

/// Retain once per page to map anchors back to the extractor's coordinate system.
/// Adapters must convert bottom-left coordinates to top-left before use.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PageTransform {
    crop: [f64; 4],
    rotation: Rotation,
}

impl PageTransform {
    /// The crop is [left, top, right, bottom] before rotation, in engine units.
    pub fn new(crop: [f64; 4], rotation: Rotation) -> Result<Self, AnchorError> {
        validate_rectangle(crop)?;
        Ok(Self { crop, rotation })
    }

    /// Map a fully visible engine rectangle to the displayed page.
    pub fn normalize(self, coords: [f64; 4]) -> Result<BoundingBox, AnchorError> {
        validate_rectangle(coords)?;
        let [x, y, end_x, end_y] = self.crop;
        let [l, t, r, b] = coords;
        if l < x || t < y || r > end_x || b > end_y {
            return Err(AnchorError::OutsidePage(coords));
        }
        let width = end_x - x;
        let height = end_y - y;
        let (left, right) = ((l - x) / width, (r - x) / width);
        let (top, bottom) = ((t - y) / height, (b - y) / height);
        BoundingBox::new(match self.rotation {
            Rotation::Zero => [left, top, right, bottom],
            Rotation::Clockwise90 => [1. - bottom, left, 1. - top, right],
            Rotation::Clockwise180 => [1. - right, 1. - bottom, 1. - left, 1. - top],
            Rotation::Clockwise270 => [top, 1. - right, bottom, 1. - left],
        })
    }

    /// Undo the display rotation and crop normalization.
    pub fn to_engine(self, bounds: BoundingBox) -> [f64; 4] {
        let [l, t, r, b] = bounds.coordinates();
        let [left, top, right, bottom] = match self.rotation {
            Rotation::Zero => [l, t, r, b],
            Rotation::Clockwise90 => [t, 1. - r, b, 1. - l],
            Rotation::Clockwise180 => [1. - r, 1. - b, 1. - l, 1. - t],
            Rotation::Clockwise270 => [1. - b, l, 1. - t, r],
        };
        let [x, y, end_x, end_y] = self.crop;
        let width = end_x - x;
        let height = end_y - y;
        [
            x + left * width,
            y + top * height,
            x + right * width,
            y + bottom * height,
        ]
    }
}
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn identical_regions_are_distinguished_by_source_version_and_page() {
        let anchor = |bytes: &[u8], version, page| SourceRegion {
            source: SourceId::from_bytes(bytes),
            version: ExtractionVersion(version),
            page: PageIndex::new(page, 2).unwrap(),
            bounds: BoundingBox::new([0., 0., 1., 1.]).unwrap(),
        };
        let original = anchor(b"pdf", 1, 0);
        assert_eq!(original, anchor(b"pdf", 1, 0));
        assert_ne!(original, anchor(b"PDF", 1, 0));
        assert_ne!(original, anchor(b"pdf", 2, 0));
        assert_ne!(original, anchor(b"pdf", 1, 1));
    }

    #[test]
    fn page_indices_are_zero_based_and_bounded() {
        assert_eq!(PageIndex::new(499, 500).unwrap().get(), 499);
        for (page, count) in [(0, 0), (500, 500), (u32::MAX, 1)] {
            assert!(PageIndex::new(page, count).is_err());
        }
    }

    #[test]
    fn invalid_bounds_are_rejected() {
        for coords in [
            [-0.1, 0., 1., 1.],
            [0., 0., 1., 1.01],
            [0., 0., 0., 1.],
            [0., 1., 1., 0.],
            [0., f64::NAN, 1., 1.],
            [0., 0., f64::INFINITY, 1.],
        ] {
            assert!(BoundingBox::new(coords).is_err());
        }
    }

    #[test]
    fn cropped_regions_round_trip_at_every_rotation() {
        let raw = [30., 50., 70., 70.];
        for (rotation, expected) in [
            (Rotation::Zero, [0.125, 0.25, 0.375, 0.5]),
            (Rotation::Clockwise90, [0.5, 0.125, 0.75, 0.375]),
            (Rotation::Clockwise180, [0.625, 0.5, 0.875, 0.75]),
            (Rotation::Clockwise270, [0.25, 0.625, 0.5, 0.875]),
        ] {
            let transform = PageTransform::new([10., 30., 170., 110.], rotation).unwrap();
            let bounds = transform.normalize(raw).unwrap();
            assert_eq!(bounds.coordinates(), expected);
            assert_eq!(transform.to_engine(bounds), raw);
        }
    }

    #[test]
    fn fractional_engine_coordinates_survive_round_trip() {
        let transform =
            PageTransform::new([-5.3, 8.7, 611.6, 812.2], Rotation::Clockwise270).unwrap();
        let raw = [7.11, 15.23, 201.35, 406.48];
        let restored = transform.to_engine(transform.normalize(raw).unwrap());
        for (actual, expected) in restored.into_iter().zip(raw) {
            assert!((actual - expected).abs() < 1e-10);
        }
    }

    #[test]
    fn invalid_crops_and_regions_outside_the_crop_are_rejected() {
        assert!(PageTransform::new([0., 0., 0., 1.], Rotation::Zero).is_err());
        assert!(PageTransform::new([-f64::MAX, 0., f64::MAX, 1.], Rotation::Zero).is_err());
        let transform = PageTransform::new([1., 1., 10., 10.], Rotation::Zero).unwrap();
        assert!(transform.normalize([0., 1., 2., 3.]).is_err());
    }
}
