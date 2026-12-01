# مرجع API دفتر نقشه‌برداری دشت

مسیرهای سرویس از طرح OpenAPI ساخته شده‌اند.

- مسیر `POST /api/v1/auth/login`: Issue a temporary identity token for the isolated benchmark.
- مسیر `GET /api/v1/parcels`: Return public parcel outlines without owner identity.
- مسیر `GET /api/v1/parcels/{parcel_id}/owner`: Return owner contact details to an authenticated survey identity.
- مسیر `POST /api/v1/parcels/{parcel_id}/surveys`: Create a draft survey for an existing parcel.
- مسیر `GET /api/v1/surveys`: List surveys for the signed-in surveyor or reviewer.
- مسیر `GET /api/v1/surveys/{survey_id}`: Return a survey record to a surveyor or reviewer.
- مسیر `POST /api/v1/surveys/{survey_id}/approve`: Approve a submitted field survey.
- مسیر `POST /api/v1/surveys/{survey_id}/submit`: Submit the current surveyor's draft for review.
- مسیر `GET /health`: Report service readiness.
