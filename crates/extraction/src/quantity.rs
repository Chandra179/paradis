//! Exact decimal operations and the supported quantity equivalences.

use std::{borrow::Cow, cmp::Ordering};

use crate::CandidateValue;

/// Version of the quantity equivalences used for evidence review.
pub const QUANTITY_COMPARISON_VERSION: &str = "quantity-equivalence-v3";

impl CandidateValue {
    /// Produces a comparison value while preserving the source candidate.
    ///
    /// Applies spelling aliases and exact decimal scale shifts for supported units.
    /// Unknown units and non-quantity candidates retain their original values.
    pub fn comparison_value(&self) -> Cow<'_, Self> {
        let converted = match self {
            Self::Quantity { value, unit } => unit_conversion(unit).and_then(|(unit, shift)| {
                Some(Self::Quantity {
                    value: shift_decimal(value, shift, false)?,
                    unit: unit.into_owned(),
                })
            }),
            Self::QuantityRange { lower, upper, unit } => {
                unit_conversion(unit).and_then(|(unit, shift)| {
                    Some(Self::QuantityRange {
                        lower: shift_decimal(lower, shift, false)?,
                        upper: shift_decimal(upper, shift, false)?,
                        unit: unit.into_owned(),
                    })
                })
            }
            _ => None,
        };
        match converted {
            Some(value) if value != *self => Cow::Owned(value),
            _ => Cow::Borrowed(self),
        }
    }
}

fn unit_conversion(unit: &str) -> Option<(Cow<'static, str>, i32)> {
    let key = unit
        .split_ascii_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .to_ascii_lowercase();
    if let Some(code) = currency_code(&key) {
        return Some((Cow::Borrowed(code), 0));
    }
    if let Some((currency, period)) = key.rsplit_once(" per ").or_else(|| key.rsplit_once(" a "))
        && matches!(period, "day" | "week" | "month" | "year")
        && let Some(code) = currency_code(currency)
    {
        return Some((Cow::Owned(format!("{code} per {period}")), 0));
    }
    let (unit, shift) = match key.as_str() {
        "%" | "percent" | "per cent" => ("%", 0),
        "percentage point" | "percentage points" => ("percentage point", 0),
        "kilogram" | "kilograms" | "kg" => ("kg", 0),
        "gram" | "grams" | "g" => ("kg", -3),
        "milligram" | "milligrams" | "mg" => ("kg", -6),
        "kilometer" | "kilometers" | "kilometre" | "kilometres" | "km" => ("m", 3),
        "meter" | "meters" | "metre" | "metres" | "m" => ("m", 0),
        "cm" => ("m", -2),
        "mm" => ("m", -3),
        "millisecond" | "milliseconds" | "ms" => ("s", -3),
        "second" | "seconds" | "s" => ("s", 0),
        "minute" | "minutes" => ("minute", 0),
        "hour" | "hours" => ("hour", 0),
        "day" | "days" => ("day", 0),
        "week" | "weeks" => ("week", 0),
        "month" | "months" => ("month", 0),
        "year" | "years" => ("year", 0),
        "liter" | "liters" | "litre" | "litres" => ("L", 0),
        "byte" | "bytes" => ("byte", 0),
        "kwh" => ("kWh", 0),
        _ => return None,
    };
    Some((Cow::Borrowed(unit), shift))
}

fn currency_code(symbol: &str) -> Option<&'static str> {
    Some(match symbol {
        "€" | "eur" => "EUR",
        "us$" | "us $" | "usd" => "USD",
        "gbp" => "GBP",
        "$" => "$",
        "£" => "£",
        _ => return None,
    })
}

pub(crate) fn decimal_order(left: &str, right: &str) -> Option<Ordering> {
    let left = shift_decimal(left, 0, false)?;
    let right = shift_decimal(right, 0, false)?;
    let (left_negative, right_negative) = (left.starts_with('-'), right.starts_with('-'));
    if left_negative != right_negative {
        return Some(right_negative.cmp(&left_negative));
    }
    let left = left.trim_start_matches('-');
    let right = right.trim_start_matches('-');
    let (left_integer, left_fraction) = left.split_once('.').unwrap_or((left, ""));
    let (right_integer, right_fraction) = right.split_once('.').unwrap_or((right, ""));
    let magnitude = left_integer
        .len()
        .cmp(&right_integer.len())
        .then_with(|| left_integer.cmp(right_integer))
        .then_with(|| left_fraction.cmp(right_fraction));
    Some(if left_negative {
        magnitude.reverse()
    } else {
        magnitude
    })
}

pub(crate) fn shift_decimal(value: &str, places: i32, keep_precision: bool) -> Option<String> {
    let (sign, unsigned) = value.split_at(usize::from(value.starts_with(['+', '-'])));
    let (integer, fraction) = unsigned.split_once('.').unwrap_or((unsigned, ""));
    if integer.is_empty()
        || !integer
            .bytes()
            .chain(fraction.bytes())
            .all(|digit| digit.is_ascii_digit())
    {
        return None;
    }

    let mut digits = format!("{integer}{fraction}");
    let point = i64::try_from(integer.len())
        .ok()?
        .checked_add(i64::from(places))?;
    let (integer, fraction) = if point < 0 {
        digits.insert_str(0, &"0".repeat(usize::try_from(point.unsigned_abs()).ok()?));
        ("", digits.as_str())
    } else {
        let point = usize::try_from(point).ok()?;
        if digits.len() < point {
            digits.push_str(&"0".repeat(point - digits.len()));
        }
        digits.split_at(point)
    };

    let integer = integer.trim_start_matches('0');
    let integer = if integer.is_empty() { "0" } else { integer };
    let (sign, fraction) = if keep_precision {
        (sign, fraction)
    } else {
        let fraction = fraction.trim_end_matches('0');
        let sign = if sign == "-" && (integer != "0" || !fraction.is_empty()) {
            "-"
        } else {
            ""
        };
        (sign, fraction)
    };
    if fraction.is_empty() {
        Some(format!("{sign}{integer}"))
    } else {
        Some(format!("{sign}{integer}.{fraction}"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn quantity(value: &str, unit: &str) -> CandidateValue {
        CandidateValue::Quantity {
            value: value.to_owned(),
            unit: unit.to_owned(),
        }
    }

    #[test]
    fn compares_exact_scalars_with_unit_equivalences() {
        for (value, unit, expected_value, expected_unit) in [
            ("+012.000", "Per\tCent", "12", "%"),
            ("3000", "grams", "3", "kg"),
            ("-001.250", "mg", "-0.00000125", "kg"),
            ("1.2", "km", "1200", "m"),
            ("1500", "milliseconds", "1.5", "s"),
            ("-0.000", "percentage points", "0", "percentage point"),
            ("12.00", "US $", "12", "USD"),
            ("12.00", "US$ a week", "12", "USD per week"),
            ("12.00", "$ a week", "12", "$ per week"),
            (
                "12345678901234567890.00100",
                "kg",
                "12345678901234567890.001",
                "kg",
            ),
        ] {
            assert_eq!(
                *quantity(value, unit).comparison_value(),
                quantity(expected_value, expected_unit)
            );
        }
        assert_ne!(
            quantity("3", "$").comparison_value(),
            quantity("3", "USD").comparison_value()
        );
        assert_ne!(
            quantity("3", "$ per week").comparison_value(),
            quantity("3", "USD per week").comparison_value()
        );
        assert_ne!(
            quantity("2", "%").comparison_value(),
            quantity("2", "percentage points").comparison_value()
        );
    }

    #[test]
    fn scaling_preserves_extracted_precision() {
        assert_eq!(
            shift_decimal("+0001.0200", 3, true).as_deref(),
            Some("+1020.0")
        );
        assert_eq!(shift_decimal("-0.000", 3, true).as_deref(), Some("-0"));
    }

    #[test]
    fn compares_currency_ranges_without_assigning_bare_symbols_to_currencies() {
        let weekly = |unit: &str| CandidateValue::QuantityRange {
            lower: "900.0".to_owned(),
            upper: "1200.00".to_owned(),
            unit: unit.to_owned(),
        };
        let qualified = weekly("US $ a week");
        let canonical = weekly("USD per week");
        assert_eq!(qualified.comparison_value(), canonical.comparison_value());
        assert_ne!(
            weekly("$ a week").comparison_value(),
            canonical.comparison_value()
        );
        assert_ne!(
            weekly("USD a month").comparison_value(),
            canonical.comparison_value()
        );
    }
}
