//! Shared deadline parsing and checks for retained evidence.

use time::{OffsetDateTime, format_description::well_known::Rfc3339};

use crate::error::AppError;

#[derive(Debug, Clone, Copy, Default)]
pub(crate) struct Deadline(pub(crate) Option<i64>);

impl Deadline {
    pub(crate) fn parse(input: Option<&str>) -> Result<Self, AppError> {
        let Some(input) = input else {
            return Ok(Self::default());
        };
        let date = OffsetDateTime::parse(input, &Rfc3339)
            .map_err(|_| AppError::BadRequest("retain_until must be an RFC 3339 timestamp"))?;
        Ok(Self(Some(date.unix_timestamp())))
    }

    pub(crate) fn expired(self) -> bool {
        self.0
            .is_some_and(|limit| limit <= OffsetDateTime::now_utc().unix_timestamp())
    }

    pub(crate) fn restrict_to(&mut self, other: Option<i64>) {
        if let Some(other) = other {
            self.0 = Some(self.0.map_or(other, |current| current.min(other)));
        }
    }
}
