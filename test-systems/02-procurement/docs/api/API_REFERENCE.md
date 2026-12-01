# مرجع API (تولیدشده از OpenAPI)

تعداد عملیات: 139

## auth

ورود، خروج و هویت کاربر

### `POST /api/v1/auth/login`: ورود به سامانه

- operationId: `login`
- شرح: نام کاربری و رمز را بررسی می‌کند و توکن Bearer همراه با خلاصه‌ی کاربر برمی‌گرداند. حساب غیرفعال اجازه‌ی ورود ندارد.
- بدنه:
  - `username` (string, الزامی)
  - `password` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: خیر (مسیر عمومی)

### `POST /api/v1/auth/logout`: خروج از سامانه

- operationId: `logout`
- شرح: نشست جاری کاربر را حذف می‌کند. پس از خروج، توکن فعلی دیگر معتبر نیست.
- پاسخ‌ها: 200
- نیاز به توکن: بله

### `GET /api/v1/auth/me`: کاربر جاری

- operationId: `whoami`
- شرح: خلاصه‌ی کاربر صاحب توکن را برمی‌گرداند؛ همان فیلدهای پاسخ ورود.
- پاسخ‌ها: 200
- نیاز به توکن: بله

### `POST /api/v1/auth/change-password`: تغییر رمز عبور

- operationId: `change_password`
- شرح: رمز فعلی را بررسی و رمز جدید را ذخیره می‌کند. رمز جدید باید دست‌کم ده نویسه باشد و نشست‌های دیگر کاربر حذف می‌شوند.
- بدنه:
  - `current_password` (string, الزامی)
  - `new_password` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## users

کاربران و پروفایل

### `GET /api/v1/users/me`: پروفایل من

- operationId: `get_my_profile`
- شرح: پروفایل کاربر جاری را با کد ملی ماسک‌شده برمی‌گرداند.
- پاسخ‌ها: 200
- نیاز به توکن: بله

### `PATCH /api/v1/users/me`: ویرایش پروفایل من

- operationId: `update_my_profile`
- شرح: فقط ایمیل و تلفن کاربر جاری قابل ویرایش است. هر فیلد دیگری خطای اعتبارسنجی می‌دهد.
- بدنه:
  - `email` (string|null)
  - `phone` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/users`: فهرست کاربران

- operationId: `list_users`
- شرح: فهرست صفحه‌بندی‌شده‌ی کاربران برای مدیر سامانه، بدون کد ملی.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/users`: ایجاد کاربر

- operationId: `create_user`
- شرح: کاربر جدید با نقش، واحد یا تأمین‌کننده‌ی مربوط ایجاد می‌کند. نام کاربری تکراری پذیرفته نمی‌شود.
- بدنه:
  - `username` (string, الزامی)
  - `password` (string, الزامی)
  - `full_name` (string, الزامی)
  - `role` (string, الزامی)
  - `department_code` (string|null)
  - `vendor_id` (integer|null)
  - `email` (string, الزامی)
  - `phone` (string, الزامی)
  - `national_id` (string, الزامی)
  - `personnel_code` (string, الزامی)
  - `grade` (integer, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/users/directory`: دفترچه‌ی کارکنان

- operationId: `staff_directory`
- شرح: فهرست کارکنان فعال سازمان با نام، واحد، ایمیل و تلفن. کاربران تأمین‌کننده در آن نیستند.
- پارامترها: `department_code` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/users/{user_id}`: پروفایل کامل کاربر

- operationId: `get_user`
- شرح: پروفایل کامل یک کاربر شامل کد ملی، شماره‌ی پرسنلی و پایه‌ی حقوقی را برمی‌گرداند.
- پارامترها: `user_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `PATCH /api/v1/users/{user_id}`: ویرایش کاربر

- operationId: `update_user`
- شرح: مدیر سامانه مشخصات کاربر را ویرایش می‌کند. نقش و نام کاربری قابل تغییر نیستند.
- پارامترها: `user_id` (path, integer, الزامی)
- بدنه:
  - `full_name` (string|null)
  - `email` (string|null)
  - `phone` (string|null)
  - `department_code` (string|null)
  - `grade` (integer|null)
  - `personnel_code` (string|null)
  - `is_active` (boolean|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/users/{user_id}/deactivate`: غیرفعال‌کردن کاربر

- operationId: `deactivate_user`
- شرح: حساب کاربر را غیرفعال و همه‌ی نشست‌های او را حذف می‌کند. مدیر سامانه نمی‌تواند حساب خودش را غیرفعال کند.
- پارامترها: `user_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/users/{user_id}/reset-password`: بازنشانی رمز کاربر

- operationId: `reset_user_password`
- شرح: مدیر سامانه رمز تازه‌ای برای کاربر تعیین می‌کند و همه‌ی نشست‌های او حذف می‌شوند.
- پارامترها: `user_id` (path, integer, الزامی)
- بدنه:
  - `new_password` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## departments

واحدهای سازمانی

### `GET /api/v1/departments`: فهرست واحدها

- operationId: `list_departments`
- شرح: فهرست واحدهای سازمانی با کد، نام، مرکز هزینه و نام مدیر واحد.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/departments`: ایجاد واحد

- operationId: `create_department`
- شرح: مدیر سامانه واحد سازمانی جدید با کد یکتا تعریف می‌کند. کد تکراری پذیرفته نمی‌شود.
- بدنه:
  - `code` (string, الزامی)
  - `name` (string, الزامی)
  - `cost_center` (string, الزامی)
  - `manager_username` (string|null)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/departments/{dept_id}`: جزئیات واحد

- operationId: `get_department`
- شرح: جزئیات یک واحد سازمانی به‌همراه تعداد اعضای فعال آن.
- پارامترها: `dept_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `PATCH /api/v1/departments/{dept_id}`: ویرایش واحد

- operationId: `update_department`
- شرح: مدیر سامانه نام، مرکز هزینه یا مدیر واحد را تغییر می‌دهد.
- پارامترها: `dept_id` (path, integer, الزامی)
- بدنه:
  - `name` (string|null)
  - `cost_center` (string|null)
  - `manager_username` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/departments/{dept_id}/members`: اعضای واحد

- operationId: `list_department_members`
- شرح: فهرست اعضای یک واحد با نام کاربری، نام، نقش، ایمیل و تلفن. مدیر واحد فقط اعضای واحد خودش را می‌بیند.
- پارامترها: `dept_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/departments/{dept_id}/requisition-summary`: خلاصه‌ی درخواست‌های واحد

- operationId: `department_requisition_summary`
- شرح: تعداد درخواست‌های خرید واحد به تفکیک وضعیت و جمع مبالغ برآوردی. مدیر واحد فقط واحد خودش را می‌بیند.
- پارامترها: `dept_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## delegations

تفویض اختیار تأیید واحد

### `GET /api/v1/delegations`: فهرست تفویض‌ها

- operationId: `list_delegations`
- شرح: مدیر واحد تفویض‌های صادرشده‌ی خودش و درخواست‌کننده تفویض‌های دریافتی خودش را می‌بیند. مدیر خرید و حسابرس همه را می‌بینند.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/delegations`: ایجاد تفویض

- operationId: `create_delegation`
- شرح: مدیر واحد اختیار تأیید واحد را حداکثر برای ۳۰ روز به یک درخواست‌کننده‌ی فعال همان واحد می‌سپارد. هر مدیر در هر زمان فقط یک تفویض فعال دارد.
- بدنه:
  - `delegate_username` (string, الزامی)
  - `valid_days` (integer, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `DELETE /api/v1/delegations/{delegation_id}`: لغو تفویض

- operationId: `revoke_delegation`
- شرح: صادرکننده‌ی تفویض یا مدیر سامانه تفویض را غیرفعال می‌کند. برای دیگران تفویض یافت‌نشده تلقی می‌شود.
- پارامترها: `delegation_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## budgets

بودجه‌ی واحدها و دفتر بودجه

### `GET /api/v1/budgets`: فهرست بودجه‌ها

- operationId: `list_budgets`
- شرح: بودجه‌ی واحدها را با تخصیص، تعهد، هزینه و مانده برمی‌گرداند. فیلتر سال مالی و کد واحد اختیاری است.
- پارامترها: `fiscal_year` (query, enum)؛ `department_code` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/budgets`: ایجاد بودجه

- operationId: `create_budget`
- شرح: بودجه‌ی سالانه‌ی یک واحد را با مبلغ تخصیص ایجاد می‌کند. برای هر واحد در هر سال فقط یک بودجه مجاز است و تخصیص در دفتر بودجه ثبت می‌شود.
- بدنه:
  - `department_code` (string, الزامی)
  - `fiscal_year` (integer, الزامی)
  - `allocated` (integer, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/budgets/{budget_id}`: جزئیات بودجه

- operationId: `get_budget`
- شرح: جزئیات یک بودجه و مانده‌ی آن را برمی‌گرداند. مدیر واحد فقط بودجه‌ی واحد خودش را می‌بیند.
- پارامترها: `budget_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/budgets/{budget_id}/transfer`: انتقال بودجه

- operationId: `transfer_budget`
- شرح: بخشی از مانده‌ی یک بودجه را به بودجه‌ی واحد دیگری در همان سال مالی منتقل می‌کند. مبلغ نباید از مانده‌ی مبدا بیشتر باشد و هر دو طرف در دفتر بودجه ثبت می‌شوند.
- پارامترها: `budget_id` (path, integer, الزامی)
- بدنه:
  - `to_budget_id` (integer, الزامی)
  - `amount` (integer, الزامی)
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/budgets/{budget_id}/ledger`: دفتر بودجه

- operationId: `budget_ledger`
- شرح: ردیف‌های دفتر یک بودجه شامل تخصیص، تعهد، هزینه و انتقال را برمی‌گرداند. مدیر واحد فقط دفتر بودجه‌ی واحد خودش را می‌بیند.
- پارامترها: `budget_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## vendors

تأمین‌کنندگان، ارزیابی، قرارداد و اطلاعات بانکی

### `GET /api/v1/vendors`: فهرست تأمین‌کنندگان

- operationId: `list_vendors`
- شرح: فهرست صفحه‌بندی‌شده‌ی تأمین‌کنندگان با فیلدهای پایه. نقش‌های خرید و حسابرس شناسه‌ی ملی مالیاتی و سطح ریسک را هم می‌بینند.
- پارامترها: `status` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/vendors`: ثبت تأمین‌کننده

- operationId: `create_vendor`
- شرح: کارشناس خرید تأمین‌کننده‌ی جدید را با وضعیت در انتظار تأیید ثبت می‌کند. شناسه‌ی ملی مالیاتی باید یکتا باشد.
- بدنه:
  - `name` (string, الزامی)
  - `national_tax_id` (string, الزامی)
  - `registration_no` (string, الزامی)
  - `iban` (string|null)
  - `bank_name` (string|null)
  - `contact_name` (string, الزامی)
  - `contact_phone` (string, الزامی)
  - `email` (string, الزامی)
  - `address` (string, الزامی)
  - `category` (string, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/vendors/{vendor_id}`: جزئیات تأمین‌کننده

- operationId: `get_vendor`
- شرح: جزئیات یک تأمین‌کننده. شبا برای حسابداری و مدیر مالی کامل و برای سایرین ماسک‌شده است؛ ارزیابی‌ها و سطح ریسک فقط برای خرید و حسابرس.
- پارامترها: `vendor_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `PATCH /api/v1/vendors/{vendor_id}`: ویرایش تأمین‌کننده

- operationId: `update_vendor`
- شرح: ویرایش نام و اطلاعات تماس و دسته‌ی تأمین‌کننده. وضعیت از این مسیر تغییر نمی‌کند.
- پارامترها: `vendor_id` (path, integer, الزامی)
- بدنه:
  - `name` (string|null)
  - `contact_name` (string|null)
  - `contact_phone` (string|null)
  - `email` (string|null)
  - `address` (string|null)
  - `category` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/vendors/{vendor_id}/approve`: تأیید تأمین‌کننده

- operationId: `approve_vendor`
- شرح: مدیر خرید تأمین‌کننده‌ی در انتظار تأیید را تأیید می‌کند. سایر وضعیت‌ها قابل تأیید نیستند.
- پارامترها: `vendor_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/vendors/{vendor_id}/blacklist`: مسدودسازی تأمین‌کننده

- operationId: `blacklist_vendor`
- شرح: مدیر خرید تأمین‌کننده را با ذکر دلیل مسدود می‌کند. تأمین‌کننده‌ی مسدود دوباره مسدود نمی‌شود.
- پارامترها: `vendor_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/vendors/{vendor_id}/evaluations`: ارزیابی‌های تأمین‌کننده

- operationId: `list_vendor_evaluations`
- شرح: فهرست امتیازها، توضیحات و ارزیاب‌های یک تأمین‌کننده برای نقش‌های خرید و حسابرس.
- پارامترها: `vendor_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/vendors/{vendor_id}/evaluations`: ثبت ارزیابی تأمین‌کننده

- operationId: `create_vendor_evaluation`
- شرح: کارشناس یا مدیر خرید امتیاز ۱ تا ۵ همراه با توضیح برای تأمین‌کننده ثبت می‌کند.
- پارامترها: `vendor_id` (path, integer, الزامی)
- بدنه:
  - `score` (integer, الزامی)
  - `comment` (string, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/vendors/{vendor_id}/contracts`: قراردادهای تأمین‌کننده

- operationId: `list_vendor_contracts`
- شرح: فهرست قراردادهای چارچوب تأمین‌کننده همراه با سقف، مصرف و مانده.
- پارامترها: `vendor_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/vendors/{vendor_id}/contracts`: ثبت قرارداد چارچوب

- operationId: `create_vendor_contract`
- شرح: مدیر خرید برای تأمین‌کننده‌ی تأییدشده قرارداد چارچوب با بازه‌ی اعتبار و سقف مبلغ ثبت می‌کند. شماره‌ی قرارداد یکتاست.
- پارامترها: `vendor_id` (path, integer, الزامی)
- بدنه:
  - `contract_no` (string, الزامی)
  - `valid_from` (string, الزامی)
  - `valid_to` (string, الزامی)
  - `max_amount` (integer, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/vendors/{vendor_id}/payment-profile`: اطلاعات بانکی تأمین‌کننده

- operationId: `get_vendor_payment_profile`
- شرح: شبا و نام بانک تأمین‌کننده. حسابداری و مدیر مالی شبای کامل و مدیر خرید و حسابرس فقط چهار رقم آخر را می‌بینند.
- پارامترها: `vendor_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `PUT /api/v1/vendors/{vendor_id}/payment-profile`: به‌روزرسانی اطلاعات بانکی

- operationId: `update_vendor_payment_profile`
- شرح: کارشناس حسابداری شبا و نام بانک تأمین‌کننده را ثبت می‌کند. تغییر در دفتر رویداد ثبت می‌شود.
- پارامترها: `vendor_id` (path, integer, الزامی)
- بدنه:
  - `iban` (string, الزامی)
  - `bank_name` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/vendors/{vendor_id}/documents`: مدارک تأمین‌کننده

- operationId: `list_vendor_documents`
- شرح: فهرست فراداده‌ی مدارک بارگذاری‌شده برای تأمین‌کننده، بدون محتوای فایل.
- پارامترها: `vendor_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/vendors/{vendor_id}/documents`: بارگذاری مدرک تأمین‌کننده

- operationId: `upload_vendor_document`
- شرح: کارشناس خرید مدرک تأمین‌کننده را با طبقه‌بندی داخلی یا محرمانه بارگذاری می‌کند. حجم و نوع فایل طبق قواعد پیوست بررسی و sha256 محاسبه می‌شود.
- پارامترها: `vendor_id` (path, integer, الزامی)
- بدنه:
  - `filename` (string, الزامی)
  - `mime_type` (string, الزامی)
  - `classification` (string, الزامی)
  - `content_base64` (string, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

## vendor-portal

پورتال تأمین‌کننده

### `GET /api/v1/portal/profile`: پروفایل تأمین‌کننده

- operationId: `portal_get_profile`
- شرح: مشخصات تأمین‌کننده‌ی متصل به حساب پورتال. شبا به‌صورت ماسک‌شده نمایش داده می‌شود.
- پاسخ‌ها: 200
- نیاز به توکن: بله

### `PATCH /api/v1/portal/profile`: ویرایش پروفایل تأمین‌کننده

- operationId: `portal_update_profile`
- شرح: تأمین‌کننده اطلاعات تماس و نشانی خود را ویرایش می‌کند.
- بدنه:
  - `contact_name` (string|null)
  - `contact_phone` (string|null)
  - `email` (string|null)
  - `address` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/portal/rfqs`: استعلام‌های دعوت‌شده

- operationId: `portal_list_rfqs`
- شرح: فهرست استعلام‌هایی که تأمین‌کننده به آن‌ها دعوت شده است، همراه با وضعیت پیشنهاد خودش.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/portal/rfqs/{rfq_id}`: جزئیات استعلام دعوت‌شده

- operationId: `portal_get_rfq`
- شرح: جزئیات استعلام و ردیف‌های کالای درخواست برای تأمین‌کننده‌ی دعوت‌شده. پیشنهاد سایر تأمین‌کنندگان نمایش داده نمی‌شود.
- پارامترها: `rfq_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/portal/rfqs/{rfq_id}/bids`: ثبت پیشنهاد قیمت

- operationId: `portal_submit_bid`
- شرح: تأمین‌کننده‌ی تأییدشده و دعوت‌شده تا پیش از مهلت و فقط یک‌بار برای استعلام باز پیشنهاد ثبت می‌کند.
- پارامترها: `rfq_id` (path, integer, الزامی)
- بدنه:
  - `total_price` (integer, الزامی)
  - `validity_days` (integer, الزامی)
  - `delivery_days` (integer, الزامی)
  - `note` (string|null)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/portal/bids`: پیشنهادهای من

- operationId: `portal_list_bids`
- شرح: فهرست پیشنهادهای ثبت‌شده توسط تأمین‌کننده‌ی جاری.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/portal/bids/{bid_id}`: جزئیات پیشنهاد

- operationId: `portal_get_bid`
- شرح: جزئیات یکی از پیشنهادهای تأمین‌کننده‌ی جاری. پیشنهاد دیگران یافت نمی‌شود.
- پارامترها: `bid_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `PATCH /api/v1/portal/bids/{bid_id}`: ویرایش پیشنهاد

- operationId: `portal_update_bid`
- شرح: تأمین‌کننده پیشنهاد ثبت‌شده‌ی خود را تا پیش از مهلت و در استعلام باز ویرایش می‌کند.
- پارامترها: `bid_id` (path, integer, الزامی)
- بدنه:
  - `total_price` (integer|null)
  - `validity_days` (integer|null)
  - `delivery_days` (integer|null)
  - `note` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `DELETE /api/v1/portal/bids/{bid_id}`: پس‌گرفتن پیشنهاد

- operationId: `portal_withdraw_bid`
- شرح: تأمین‌کننده پیشنهاد خود را تا پیش از مهلت و در استعلام باز پس می‌گیرد و وضعیت آن withdrawn می‌شود.
- پارامترها: `bid_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/portal/purchase-orders`: سفارش‌های من

- operationId: `portal_list_purchase_orders`
- شرح: سفارش‌های خرید صادرشده برای تأمین‌کننده‌ی جاری با وضعیت صادرشده، دریافت جزئی، دریافت‌شده یا بسته.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/portal/purchase-orders/{po_id}/acknowledge`: تأیید دریافت سفارش

- operationId: `portal_acknowledge_po`
- شرح: تأمین‌کننده دریافت سفارش صادرشده‌ی خود را تأیید می‌کند. تکرار این عملیات اثری ندارد.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/portal/invoices`: فاکتورهای من

- operationId: `portal_list_invoices`
- شرح: فهرست فاکتورهای تأمین‌کننده‌ی جاری با وضعیت و مبلغ پرداخت‌شده.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/portal/invoices`: ثبت فاکتور از پورتال

- operationId: `portal_submit_invoice`
- شرح: تأمین‌کننده‌ی تأییدشده برای سفارش صادرشده‌ی خود فاکتور ثبت می‌کند. فاکتور با منبع پورتال و وضعیت ثبت‌شده ایجاد می‌شود.
- بدنه:
  - `po_id` (integer, الزامی)
  - `vendor_invoice_no` (string, الزامی)
  - `amount` (integer, الزامی)
  - `invoice_date` (string, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

## items

کالاها و خدمات

### `GET /api/v1/items`: فهرست کالاها

- operationId: `list_items`
- شرح: فهرست صفحه‌بندی‌شده‌ی کالاها و خدمات. قیمت استاندارد فقط برای نقش‌های خرید، مدیر مالی و حسابرس نمایش داده می‌شود.
- پارامترها: `category` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/items`: ثبت کالا

- operationId: `create_item`
- شرح: کارشناس یا مدیر خرید کالا یا خدمت جدید را با واحد، دسته و قیمت استاندارد ثبت می‌کند. کد کالا خودکار ساخته می‌شود.
- بدنه:
  - `title` (string, الزامی)
  - `unit` (string, الزامی)
  - `category` (string, الزامی)
  - `standard_price` (integer, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/items/{item_id}`: جزئیات کالا

- operationId: `get_item`
- شرح: جزئیات یک کالا با همان قواعد نمایش فهرست کالاها.
- پارامترها: `item_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `PATCH /api/v1/items/{item_id}`: ویرایش کالا

- operationId: `update_item`
- شرح: کارشناس یا مدیر خرید عنوان، واحد، دسته یا قیمت استاندارد کالا را ویرایش می‌کند.
- پارامترها: `item_id` (path, integer, الزامی)
- بدنه:
  - `title` (string|null)
  - `unit` (string|null)
  - `category` (string|null)
  - `standard_price` (integer|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/items/{item_id}/deactivate`: غیرفعال‌سازی کالا

- operationId: `deactivate_item`
- شرح: مدیر خرید کالا را غیرفعال می‌کند تا در درخواست‌های جدید استفاده نشود.
- پارامترها: `item_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## requisitions

درخواست‌های خرید

### `GET /api/v1/requisitions`: فهرست درخواست‌های خرید

- operationId: `list_requisitions`
- شرح: درخواست‌هایی را که کاربر اجازه‌ی دیدنشان را دارد با صفحه‌بندی برمی‌گرداند. فیلتر بر اساس وضعیت و کد واحد ممکن است.
- پارامترها: `status` (query, enum)؛ `department_code` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/requisitions`: ثبت درخواست خرید

- operationId: `create_requisition`
- شرح: درخواست خرید جدید در واحد کاربر و با وضعیت پیش‌نویس ثبت می‌کند. شماره‌ی درخواست خودکار ساخته می‌شود.
- بدنه:
  - `title` (string, الزامی)
  - `justification` (string, الزامی)
  - `priority` (string)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/requisitions/{req_id}`: جزئیات درخواست خرید

- operationId: `get_requisition`
- شرح: جزئیات درخواست، ردیف‌ها، مبلغ و وضعیت را همراه با استعلام و سفارش مرتبط برمی‌گرداند. یادداشت داخلی فقط برای خرید و حسابرس نمایش داده می‌شود.
- پارامترها: `req_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `PATCH /api/v1/requisitions/{req_id}`: ویرایش درخواست خرید

- operationId: `update_requisition`
- شرح: عنوان، توجیه یا اولویت درخواست پیش‌نویس را تغییر می‌دهد. فقط ثبت‌کننده و فقط در وضعیت پیش‌نویس مجاز است.
- پارامترها: `req_id` (path, integer, الزامی)
- بدنه:
  - `title` (string|null)
  - `justification` (string|null)
  - `priority` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/requisitions/{req_id}/submit`: ارسال درخواست برای تأیید

- operationId: `submit_requisition`
- شرح: درخواست پیش‌نویس را پس از بررسی ردیف‌ها و مانده‌ی بودجه‌ی واحد ارسال می‌کند. مدیر واحد از ارسال مطلع می‌شود.
- پارامترها: `req_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/requisitions/{req_id}/cancel`: لغو درخواست خرید

- operationId: `cancel_requisition`
- شرح: درخواست پیش‌نویس یا ارسال‌شده را با ذکر دلیل لغو می‌کند. فقط ثبت‌کننده مجاز است و درخواست تأییدشده لغو نمی‌شود.
- پارامترها: `req_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/requisitions/{req_id}/approve`: تأیید واحد برای درخواست

- operationId: `approve_requisition`
- شرح: درخواست ارسال‌شده را در سطح واحد تأیید می‌کند. ثبت‌کننده نمی‌تواند درخواست خود را تأیید کند و مبالغ بالاتر از سقف واحد فقط با مدیر خرید تأیید می‌شوند.
- پارامترها: `req_id` (path, integer, الزامی)
- بدنه:
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/requisitions/{req_id}/reject`: رد درخواست خرید

- operationId: `reject_requisition`
- شرح: درخواست ارسال‌شده را با ذکر دلیل رد می‌کند. درخواست ردشده دوباره ارسال نمی‌شود و ثبت‌کننده مطلع می‌شود.
- پارامترها: `req_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/requisitions/{req_id}/lines`: ردیف‌های درخواست

- operationId: `list_requisition_lines`
- شرح: ردیف‌های کالا یا خدمت درخواست را با صفحه‌بندی برمی‌گرداند. فقط برای کسانی که درخواست را می‌بینند.
- پارامترها: `req_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/requisitions/{req_id}/lines`: افزودن ردیف به درخواست

- operationId: `add_requisition_line`
- شرح: ردیف جدیدی به درخواست پیش‌نویس اضافه و مبلغ کل را دوباره محاسبه می‌کند. فقط ثبت‌کننده مجاز است.
- پارامترها: `req_id` (path, integer, الزامی)
- بدنه:
  - `item_id` (integer|null)
  - `description` (string, الزامی)
  - `quantity` (integer, الزامی)
  - `unit` (string, الزامی)
  - `unit_price_estimate` (integer, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `PATCH /api/v1/requisitions/{req_id}/lines/{line_id}`: ویرایش ردیف درخواست

- operationId: `update_requisition_line`
- شرح: مشخصات یک ردیف درخواست پیش‌نویس را تغییر می‌دهد و مبلغ کل را دوباره محاسبه می‌کند. ردیف باید متعلق به همین درخواست باشد.
- پارامترها: `req_id` (path, integer, الزامی)؛ `line_id` (path, integer, الزامی)
- بدنه:
  - `item_id` (integer|null)
  - `description` (string|null)
  - `quantity` (integer|null)
  - `unit` (string|null)
  - `unit_price_estimate` (integer|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `DELETE /api/v1/requisitions/{req_id}/lines/{line_id}`: حذف ردیف درخواست

- operationId: `delete_requisition_line`
- شرح: یک ردیف را از درخواست پیش‌نویس حذف و مبلغ کل را دوباره محاسبه می‌کند. ردیف باید متعلق به همین درخواست باشد.
- پارامترها: `req_id` (path, integer, الزامی)؛ `line_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/requisitions/{req_id}/history`: تاریخچه‌ی درخواست

- operationId: `requisition_history`
- شرح: رویدادهای ثبت‌شده در دفتر برای این درخواست را به ترتیب زمان برمی‌گرداند. فقط برای کسانی که درخواست را می‌بینند.
- پارامترها: `req_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/requisitions/{req_id}/comments`: دیدگاه‌های درخواست

- operationId: `list_requisition_comments`
- شرح: دیدگاه‌های درخواست را بر اساس سطح دید برمی‌گرداند. دیدگاه‌های سطح خرید فقط برای خرید و حسابرس نمایش داده می‌شوند.
- پارامترها: `req_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/requisitions/{req_id}/comments`: افزودن دیدگاه به درخواست

- operationId: `add_requisition_comment`
- شرح: دیدگاهی با سطح دید درخواست‌کننده یا خرید ثبت می‌کند. سطح خرید فقط برای کارشناس و مدیر خرید مجاز است.
- پارامترها: `req_id` (path, integer, الزامی)
- بدنه:
  - `body` (string, الزامی)
  - `visibility` (string)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/requisitions/{req_id}/rfq-summary`: خلاصه‌ی استعلام درخواست

- operationId: `requisition_rfq_summary`
- شرح: خلاصه‌ی آخرین استعلام قیمت مرتبط با درخواست را برمی‌گرداند. اگر استعلامی وجود نداشته باشد پاسخ ۴۰۴ است.
- پارامترها: `req_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## attachments

پیوست‌ها و طبقه‌بندی

### `POST /api/v1/requisitions/{req_id}/attachments`: بارگذاری پیوست درخواست

- operationId: `upload_attachment`
- شرح: فایلی با طبقه‌بندی مشخص به درخواست پیوست می‌کند و چکیده‌ی sha256 آن را برمی‌گرداند. اندازه و نوع فایل طبق قواعد پیوست بررسی می‌شود.
- پارامترها: `req_id` (path, integer, الزامی)
- بدنه:
  - `filename` (string, الزامی)
  - `mime_type` (string, الزامی)
  - `classification` (string, الزامی)
  - `content_base64` (string, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/requisitions/{req_id}/attachments`: فهرست پیوست‌های درخواست

- operationId: `list_requisition_attachments`
- شرح: فراداده‌ی پیوست‌های قابل مشاهده‌ی درخواست را برمی‌گرداند. پیوست‌های محرمانه فقط برای خرید، حسابرس و بارگذارنده نمایش داده می‌شوند.
- پارامترها: `req_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/attachments/{attachment_id}/meta`: فراداده‌ی پیوست

- operationId: `get_attachment_meta`
- شرح: فقط فراداده‌ی پیوست را بدون محتوا برمی‌گرداند. پیوستی که کاربر به منبع یا طبقه‌بندی آن دسترسی ندارد یافت‌نشده گزارش می‌شود.
- پارامترها: `attachment_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/attachments/{attachment_id}`: دریافت پیوست

- operationId: `download_attachment`
- شرح: محتوای پیوست را به‌صورت base64 همراه با نام، نوع، طبقه‌بندی و چکیده برمی‌گرداند. دسترسی طبق قواعد طبقه‌بندی پیوست‌ها است.
- پارامترها: `attachment_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `DELETE /api/v1/attachments/{attachment_id}`: حذف پیوست

- operationId: `delete_attachment`
- شرح: پیوست را توسط بارگذارنده یا مدیر خرید حذف می‌کند. پیوست درخواستی که به مرحله‌ی سفارش رسیده باشد قابل حذف نیست.
- پارامترها: `attachment_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## rfqs

استعلام قیمت و پیشنهادها

### `GET /api/v1/rfqs`: فهرست استعلام‌ها

- operationId: `list_rfqs`
- شرح: استعلام‌های قیمت را با صفحه‌بندی و فیلتر اختیاری وضعیت برمی‌گرداند. فقط برای نقش‌های خرید و حسابرس.
- پارامترها: `status` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/rfqs`: ایجاد استعلام قیمت

- operationId: `create_rfq`
- شرح: برای درخواست تأییدشده‌ی واحد، استعلام قیمت با مهلت و فهرست تأمین‌کنندگان دعوت‌شده ایجاد می‌کند. درخواست به وضعیت در حال استعلام می‌رود و تأمین‌کنندگان مطلع می‌شوند.
- بدنه:
  - `requisition_id` (integer, الزامی)
  - `deadline_at` (string, الزامی)
  - `vendor_ids` (array, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/rfqs/{rfq_id}`: جزئیات استعلام

- operationId: `get_rfq`
- شرح: جزئیات استعلام، تأمین‌کنندگان دعوت‌شده و تعداد پیشنهادها را برمی‌گرداند. فقط برای نقش‌های خرید و حسابرس.
- پارامترها: `rfq_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/rfqs/{rfq_id}/invitations`: دعوت تأمین‌کنندگان به استعلام

- operationId: `invite_vendors`
- شرح: تأمین‌کنندگان تأییدشده را به استعلام باز دعوت می‌کند. دعوت‌های تکراری نادیده گرفته می‌شوند.
- پارامترها: `rfq_id` (path, integer, الزامی)
- بدنه:
  - `vendor_ids` (array, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/rfqs/{rfq_id}/close`: بستن استعلام

- operationId: `close_rfq`
- شرح: استعلام باز را می‌بندد تا انتخاب برنده ممکن شود. استعلام غیرباز قابل بستن نیست.
- پارامترها: `rfq_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/rfqs/{rfq_id}/bids`: پیشنهادهای استعلام

- operationId: `list_rfq_bids`
- شرح: پیشنهادهای ثبت‌شده برای استعلام را با نام تأمین‌کننده و قیمت برمی‌گرداند. فقط برای نقش‌های خرید و حسابرس.
- پارامترها: `rfq_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/rfqs/{rfq_id}/award`: انتخاب برنده‌ی استعلام

- operationId: `award_rfq`
- شرح: پیشنهاد برنده را در استعلام بسته انتخاب می‌کند و سایر پیشنهادها رد می‌شوند. حداقل سه پیشنهاد یا تأیید تک‌منبعی لازم است.
- پارامترها: `rfq_id` (path, integer, الزامی)
- بدنه:
  - `bid_id` (integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/rfqs/{rfq_id}/single-source-approval`: تأیید تک‌منبعی

- operationId: `approve_single_source`
- شرح: خرید تک‌منبعی را با دلیل مکتوب برای استعلام باز یا بسته تأیید می‌کند. پس از آن انتخاب برنده با کمتر از سه پیشنهاد ممکن است.
- پارامترها: `rfq_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/rfqs/{rfq_id}/cancel`: لغو استعلام

- operationId: `cancel_rfq`
- شرح: استعلام باز یا بسته‌ای را که هنوز برنده ندارد لغو می‌کند. درخواست مرتبط به وضعیت تأییدشده‌ی واحد برمی‌گردد.
- پارامترها: `rfq_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/rfqs/{rfq_id}/evaluation-sheet`: برگه‌ی ارزیابی پیشنهادها

- operationId: `rfq_evaluation_sheet`
- شرح: پیشنهادهای فعال را بر اساس قیمت مرتب می‌کند و امتیاز قیمت نسبت به کمترین قیمت را محاسبه می‌کند. مدت تحویل و اعتبار هم نمایش داده می‌شود.
- پارامترها: `rfq_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## purchase-orders

سفارش‌های خرید

### `GET /api/v1/purchase-orders`: فهرست سفارش‌های خرید

- operationId: `list_purchase_orders`
- شرح: سفارش‌های خرید را با امکان فیلتر وضعیت و تأمین‌کننده و به‌صورت صفحه‌بندی‌شده برمی‌گرداند.
- پارامترها: `status` (query, enum)؛ `vendor_id` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/purchase-orders`: ایجاد سفارش خرید

- operationId: `create_purchase_order`
- شرح: سفارش خرید پیش‌نویس را برای درخواست خرید می‌سازد و ردیف‌ها را از درخواست کپی می‌کند. درخواست پس از آن در وضعیت سفارش‌شده قرار می‌گیرد.
- بدنه:
  - `requisition_id` (integer, الزامی)
  - `vendor_id` (integer|null)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/purchase-orders/{po_id}`: جزئیات سفارش خرید

- operationId: `get_purchase_order`
- شرح: جزئیات سفارش خرید را همراه با ردیف‌ها، جمع دریافت و جمع فاکتورها برمی‌گرداند. شبای تأمین‌کننده برای نقش‌های غیرمالی ماسک می‌شود.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `PATCH /api/v1/purchase-orders/{po_id}`: ویرایش سفارش خرید

- operationId: `update_purchase_order`
- شرح: شرایط تحویل سفارش پیش‌نویس را به‌روزرسانی می‌کند. فقط ثبت‌کننده‌ی سفارش این کار را انجام می‌دهد.
- پارامترها: `po_id` (path, integer, الزامی)
- بدنه:
  - `delivery_terms` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/purchase-orders/{po_id}/lines`: ردیف‌های سفارش خرید

- operationId: `list_po_lines`
- شرح: ردیف‌های سفارش را همراه با مقدار دریافت‌شده‌ی هر ردیف برمی‌گرداند.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/purchase-orders/{po_id}/submit`: ارسال سفارش برای تأیید

- operationId: `submit_po`
- شرح: سفارش پیش‌نویس را به وضعیت در انتظار تأیید می‌برد. تأمین‌کننده باید تأییدشده باشد.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/purchase-orders/{po_id}/approve`: تأیید سفارش خرید

- operationId: `approve_po`
- شرح: تأیید سطحی سفارش را ثبت می‌کند. سفارش تا سقف تعیین‌شده با تأیید مدیر خرید و بالاتر از آن با تأیید مدیر خرید و مدیر مالی تأیید می‌شود.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/purchase-orders/{po_id}/reject`: رد سفارش خرید

- operationId: `reject_po`
- شرح: سفارش در انتظار تأیید را با ذکر دلیل رد می‌کند. سفارش ردشده دیگر اصلاح نمی‌شود.
- پارامترها: `po_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/purchase-orders/{po_id}/issue`: صدور سفارش خرید

- operationId: `issue_po`
- شرح: سفارش تأییدشده را صادر می‌کند، مبلغ آن را در بودجه‌ی واحد تعهد می‌کند و به کاربران پورتال تأمین‌کننده اطلاع می‌دهد.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/purchase-orders/{po_id}/cancel`: لغو سفارش خرید

- operationId: `cancel_po`
- شرح: سفارش را با ذکر دلیل لغو می‌کند. در صورت صدور قبلی، تعهد بودجه‌ی سفارش آزاد می‌شود.
- پارامترها: `po_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/purchase-orders/{po_id}/force-close`: بستن اجباری سفارش خرید

- operationId: `force_close_po`
- شرح: سفارش صادرشده یا جزئی‌دریافت‌شده را با دلیل مکتوب می‌بندد و تعهد اقلام دریافت‌نشده را آزاد می‌کند. درخواست مرتبط نیز بسته می‌شود.
- پارامترها: `po_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/purchase-orders/{po_id}/approvals`: تاریخچه‌ی تأیید سفارش

- operationId: `po_approval_history`
- شرح: تأییدها و ردهای ثبت‌شده برای سفارش را به ترتیب زمان برمی‌گرداند.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/purchase-orders/{po_id}/receipts`: رسیدهای سفارش

- operationId: `po_receipts`
- شرح: رسیدهای کالای ثبت‌شده برای سفارش را برمی‌گرداند.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/purchase-orders/{po_id}/invoices`: فاکتورهای سفارش

- operationId: `po_invoices`
- شرح: فاکتورهای ثبت‌شده برای سفارش را همراه با وضعیت و مبلغ پرداخت‌شده برمی‌گرداند.
- پارامترها: `po_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## goods-receipts

رسید کالا و انبار

### `GET /api/v1/goods-receipts`: فهرست رسیدهای کالا

- operationId: `list_goods_receipts`
- شرح: رسیدهای کالای ثبت‌شده را به‌صورت صفحه‌بندی‌شده برمی‌گرداند. امکان فیلتر بر اساس سفارش وجود دارد.
- پارامترها: `po_id` (query, enum)؛ `status` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/goods-receipts`: ثبت رسید کالا

- operationId: `create_goods_receipt`
- شرح: دریافت کالای سفارش را ثبت می‌کند و موجودی انبار و مقدار دریافت‌شده‌ی ردیف‌ها را برای اقلام سالم افزایش می‌دهد. وضعیت سفارش به دریافت جزئی یا کامل تغییر می‌کند.
- بدنه:
  - `po_id` (integer, الزامی)
  - `note` (string|null)
  - `lines` (array, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/inventory`: موجودی انبار

- operationId: `list_inventory`
- شرح: موجودی فعلی هر کالا در انبار را به‌صورت صفحه‌بندی‌شده برمی‌گرداند.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/inventory/{item_id}/movements`: حرکت‌های انبار یک کالا

- operationId: `inventory_movements`
- شرح: حرکت‌های ورود و بازگشت یک کالا را به ترتیب زمان و به‌صورت صفحه‌بندی‌شده برمی‌گرداند.
- پارامترها: `item_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/goods-receipts/{gr_id}`: جزئیات رسید کالا

- operationId: `get_goods_receipt`
- شرح: رسید کالا را همراه با ردیف‌ها، وضعیت هر ردیف و مقدار برگشتی برمی‌گرداند.
- پارامترها: `gr_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/goods-receipts/{gr_id}/qc`: کنترل کیفیت رسید

- operationId: `qc_goods_receipt`
- شرح: نتیجه‌ی کنترل کیفیت رسید را ثبت می‌کند. هر رسید فقط یک‌بار کنترل می‌شود.
- پارامترها: `gr_id` (path, integer, الزامی)
- بدنه:
  - `result` (string, الزامی)
  - `note` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/goods-receipts/{gr_id}/returns`: بازگشت کالا

- operationId: `return_goods`
- شرح: بازگشت بخشی از کالای سالم پذیرفته‌شده را ثبت می‌کند و موجودی و مقدار دریافت‌شده‌ی سفارش را کاهش می‌دهد. وضعیت سفارش بازمحاسبه می‌شود.
- پارامترها: `gr_id` (path, integer, الزامی)
- بدنه:
  - `lines` (array, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## invoices

فاکتور و تطبیق سه‌طرفه

### `GET /api/v1/invoices`: فهرست فاکتورها

- operationId: `list_invoices`
- شرح: فاکتورهای ثبت‌شده را با امکان فیلتر وضعیت و تأمین‌کننده و به‌صورت صفحه‌بندی‌شده برمی‌گرداند.
- پارامترها: `status` (query, enum)؛ `vendor_id` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/invoices`: ثبت فاکتور

- operationId: `register_invoice`
- شرح: فاکتور تأمین‌کننده را برای سفارش صادرشده ثبت می‌کند. جمع فاکتورهای ردنشده‌ی سفارش نباید از مبلغ سفارش بیشتر شود.
- بدنه:
  - `vendor_invoice_no` (string, الزامی)
  - `vendor_id` (integer, الزامی)
  - `po_id` (integer, الزامی)
  - `amount` (integer, الزامی)
  - `invoice_date` (string, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/invoices/{invoice_id}`: جزئیات فاکتور

- operationId: `get_invoice`
- شرح: جزئیات فاکتور را همراه با پرداخت‌ها و جمع مبالغ پرداخت‌شده برمی‌گرداند.
- پارامترها: `invoice_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/invoices/{invoice_id}/match`: تطبیق سه‌طرفه‌ی فاکتور

- operationId: `match_invoice`
- شرح: مبلغ فاکتور را با ارزش کالای دریافت‌شده‌ی سفارش مقایسه می‌کند. اختلاف در محدوده‌ی مجاز به وضعیت تطبیق‌شده و در غیر این صورت به عدم تطبیق می‌انجامد.
- پارامترها: `invoice_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/invoices/{invoice_id}/approve`: تأیید فاکتور

- operationId: `approve_invoice`
- شرح: فاکتور تطبیق‌شده را تأیید می‌کند. ثبت‌کننده‌ی فاکتور نمی‌تواند آن را تأیید کند.
- پارامترها: `invoice_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/invoices/{invoice_id}/reject`: رد فاکتور

- operationId: `reject_invoice`
- شرح: فاکتور ثبت‌شده، تطبیق‌شده یا تطبیق‌نشده را با ذکر دلیل رد می‌کند. فاکتور ردشده قابل تأیید یا پرداخت نیست.
- پارامترها: `invoice_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/invoices/{invoice_id}/match-report`: گزارش تطبیق فاکتور

- operationId: `invoice_match_report`
- شرح: مقدار مورد انتظار، مبلغ فاکتور، اختلاف درصدی و ریز ارزش دریافت‌شده‌ی هر ردیف سفارش را برمی‌گرداند.
- پارامترها: `invoice_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## payments

پرداخت‌ها

### `POST /api/v1/invoices/{invoice_id}/payments`: ایجاد درخواست پرداخت

- operationId: `create_payment`
- شرح: برای فاکتور قابل پرداخت، درخواست پرداخت ایجاد می‌کند. پرداخت تا سقف تعیین‌شده مستقیماً تأییدشده است و بالاتر از آن به تأیید مدیر مالی نیاز دارد.
- پارامترها: `invoice_id` (path, integer, الزامی)
- بدنه:
  - `amount` (integer, الزامی)
- پاسخ‌ها: 201، 422
- نیاز به توکن: بله

### `GET /api/v1/payments`: فهرست پرداخت‌ها

- operationId: `list_payments`
- شرح: پرداخت‌ها را با امکان فیلتر وضعیت و فاکتور و به‌صورت صفحه‌بندی‌شده برمی‌گرداند.
- پارامترها: `status` (query, enum)؛ `invoice_id` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/payments/{payment_id}`: جزئیات پرداخت

- operationId: `get_payment`
- شرح: جزئیات پرداخت را همراه با فاکتور، تأمین‌کننده و مرجع بانکی برمی‌گرداند.
- پارامترها: `payment_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/payments/{payment_id}/approve`: تأیید پرداخت

- operationId: `approve_payment`
- شرح: پرداخت درخواست‌شده‌ی بالای سقف را توسط مدیر مالی تأیید می‌کند. درخواست‌کننده‌ی پرداخت نمی‌تواند آن را تأیید کند.
- پارامترها: `payment_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/payments/{payment_id}/execute`: اجرای پرداخت

- operationId: `execute_payment`
- شرح: پرداخت تأییدشده را اجرا می‌کند، مبلغ پرداخت‌شده‌ی فاکتور و هزینه‌ی بودجه را به‌روزرسانی می‌کند و به پورتال تأمین‌کننده اطلاع می‌دهد.
- پارامترها: `payment_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/payments/{payment_id}/reject`: رد پرداخت

- operationId: `reject_payment`
- شرح: پرداخت درخواست‌شده را با ذکر دلیل رد می‌کند.
- پارامترها: `payment_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## audit

دفتر رویدادها

### `GET /api/v1/audit/events`: فهرست رویدادها

- operationId: `list_audit_events`
- شرح: رویدادهای دفتر ممیزی، جدیدترین اول، با فیلتر موجودیت، شناسه‌ی موجودیت و نام کاربری انجام‌دهنده.
- پارامترها: `entity` (query, enum)؛ `entity_id` (query, enum)؛ `actor_username` (query, enum)؛ `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/audit/events/{event_id}`: جزئیات رویداد

- operationId: `get_audit_event`
- شرح: جزئیات یک رویداد دفتر ممیزی شامل زمان، انجام‌دهنده، عمل و موجودیت.
- پارامترها: `event_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## notifications

اعلان‌ها

### `GET /api/v1/notifications`: اعلان‌های من

- operationId: `list_notifications`
- شرح: اعلان‌های کاربر جاری؛ خوانده‌نشده‌ها اول و سپس جدیدترین‌ها.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/notifications/read-all`: خواندن همه‌ی اعلان‌ها

- operationId: `mark_all_notifications_read`
- شرح: همه‌ی اعلان‌های خوانده‌نشده‌ی کاربر جاری را خوانده‌شده علامت می‌زند و تعداد آن‌ها را برمی‌گرداند.
- پاسخ‌ها: 200
- نیاز به توکن: بله

### `POST /api/v1/notifications/{notification_id}/read`: خواندن اعلان

- operationId: `mark_notification_read`
- شرح: یک اعلان کاربر جاری را خوانده‌شده علامت می‌زند. اعلان دیگران یافت‌نشده تلقی می‌شود.
- پارامترها: `notification_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

## reports

گزارش‌ها

### `GET /api/v1/reports/spend-by-department`: گزارش هزینه به تفکیک واحد

- operationId: `report_spend_by_department`
- شرح: جمع پرداخت‌های اجراشده را برای هر واحد در یک سال مالی برمی‌گرداند. پیش‌فرض سال مالی جاری سامانه است.
- پارامترها: `fiscal_year` (query, enum)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/reports/open-purchase-orders`: گزارش سفارش‌های باز

- operationId: `report_open_purchase_orders`
- شرح: سفارش‌های صادرشده و دریافت‌جزئی را با مقدار و مبلغ مانده‌ی دریافت‌نشده برمی‌گرداند. سفارش‌های تک‌منبعی علامت single_source دارند.
- پارامترها: `limit` (query, integer)؛ `offset` (query, integer)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/reports/vendor-performance`: گزارش عملکرد تأمین‌کنندگان

- operationId: `report_vendor_performance`
- شرح: برای هر تأمین‌کننده تعداد و جمع مبلغ سفارش‌ها و میانگین امتیاز ارزیابی را برمی‌گرداند. سفارش‌های لغوشده و ردشده در جمع حساب نمی‌شوند.
- پاسخ‌ها: 200
- نیاز به توکن: بله

### `GET /api/v1/reports/payments`: گزارش پرداخت‌ها

- operationId: `report_payments`
- شرح: همه‌ی پرداخت‌ها را با شماره‌ی فاکتور و مشخصات تأمین‌کننده در قالب JSON یا CSV برمی‌گرداند. شبا و شناسه‌ی ملی تأمین‌کننده در هر دو قالب ماسک می‌شوند.
- پارامترها: `format` (query, string)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/reports/budget-utilization`: گزارش مصرف بودجه

- operationId: `report_budget_utilization`
- شرح: برای هر بودجه درصد مصرف (تعهد به‌علاوه‌ی هزینه نسبت به تخصیص) و مانده را برمی‌گرداند. فیلتر سال مالی اختیاری است.
- پارامترها: `fiscal_year` (query, enum)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `GET /api/v1/reports/cycle-times`: گزارش زمان چرخه

- operationId: `report_cycle_times`
- شرح: میانگین ساعت از ارسال درخواست تا تصمیم واحد و از تصمیم واحد تا ایجاد سفارش خرید را برمی‌گرداند.
- پاسخ‌ها: 200
- نیاز به توکن: بله

## admin

پیکربندی و داده‌ی آزمایشی

### `GET /api/v1/admin/config`: پیکربندی سامانه

- operationId: `get_config`
- شرح: پیام نگهداری و سال مالی پیش‌فرض سامانه را برمی‌گرداند.
- پاسخ‌ها: 200
- نیاز به توکن: بله

### `PATCH /api/v1/admin/config`: ویرایش پیکربندی

- operationId: `update_config`
- شرح: مدیر سامانه پیام نگهداری یا سال مالی پیش‌فرض را تغییر می‌دهد. فیلد ناشناخته پذیرفته نمی‌شود.
- بدنه:
  - `maintenance_message` (string|null)
  - `default_fiscal_year` (string|null)
- پاسخ‌ها: 200، 422
- نیاز به توکن: بله

### `POST /api/v1/admin/test-data/reset`: بازنشانی داده‌ی آزمایشی

- operationId: `reset_test_data`
- شرح: همه‌ی جدول‌ها را پاک و داده‌ی آغازین را دوباره بارگذاری می‌کند. فقط در حالت آزمایشی در دسترس است.
- پاسخ‌ها: 200
- نیاز به توکن: بله

### `GET /health`: وضعیت سرویس

- operationId: `health`
- پاسخ‌ها: 200
- نیاز به توکن: خیر (مسیر عمومی)

