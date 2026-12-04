
# ============================================================
# PERSONAL TIMELINE — FULL DYNAMIC RECORD UPDATER
# FIX: DUPLICATE DURATION TEXT
# ACTIVE + ENDED RECORDS
# ============================================================

def update_personal_timeline_durations():
    """
    Recalculate and repair Personal Timeline records.

    Fixes:
      - Removes repeated duration strings.
      - Preserves event names before the duration.
      - Synchronizes title, display_name, description,
        event_type_other, notes and import_days_text.
      - Recalculates duration using actual dates.
      - Updates active and ended records.
      - Uses Africa/Mogadishu local date.
      - Preserves end_date and record identity metadata.
    """

    import re
    from datetime import datetime, date, timezone
    from zoneinfo import ZoneInfo
    from dateutil.relativedelta import relativedelta

    try:
        now = datetime.now(timezone.utc)
        local_tz = ZoneInfo("Africa/Mogadishu")
        today = now.astimezone(local_tz).date()

        collection = mongo.db.personal_timeline

        modified_count = 0
        skipped_count = 0
        error_count = 0

        # --------------------------------------------------------
        # DATE HELPERS
        # --------------------------------------------------------

        def get_day(value):
            """Convert MongoDB date/datetime or ISO date string to date."""

            if value is None or value == "":
                return None

            if isinstance(value, datetime):
                if value.tzinfo is None:
                    value = value.replace(tzinfo=timezone.utc)

                return value.astimezone(local_tz).date()

            if isinstance(value, date):
                return value

            if isinstance(value, str) and value.strip():
                raw = value.strip()

                try:
                    return date.fromisoformat(raw[:10])
                except (ValueError, TypeError):
                    try:
                        parsed = datetime.fromisoformat(
                            raw.replace("Z", "+00:00")
                        )

                        if parsed.tzinfo is None:
                            parsed = parsed.replace(
                                tzinfo=timezone.utc
                            )

                        return parsed.astimezone(local_tz).date()

                    except (ValueError, TypeError):
                        return None

            return None

        # --------------------------------------------------------
        # DURATION FORMATTERS
        # --------------------------------------------------------

        def format_duration(years, months, days):
            """Human-readable duration for the Duration column."""

            parts = []

            if years:
                parts.append(
                    f"{years} {'Year' if years == 1 else 'Years'}"
                )

            if months:
                parts.append(
                    f"{months} {'Month' if months == 1 else 'Months'}"
                )

            parts.append(
                f"{days} {'Day' if days == 1 else 'Days'}"
            )

            return " ".join(parts)

        def format_import_duration(years, months, days):
            """Standard format used in legacy timeline text."""

            return f"{years} Yrs {months} Mnths {days} Dys"

        # --------------------------------------------------------
        # DURATION TEXT REPAIR
        # --------------------------------------------------------

        duration_token = re.compile(
            r"\b\d+\s*(?:yrs?|years?|mnths?|months?|dys?|days?)\b",
            re.IGNORECASE
        )

        def sync_text(value, new_text):
            """
            Preserve text before the first duration token.
            Replace all old/repeated duration content.
            """

            if not isinstance(value, str) or not value.strip():
                return value

            original = value.strip()
            first_match = duration_token.search(original)

            if not first_match:
                # Do not append duration to unrelated existing text.
                return value

            prefix = original[:first_match.start()].strip()
            prefix = prefix.rstrip(" \t\r\n,;:|-")

            if prefix:
                return f"{prefix} {new_text}".strip()

            return new_text

        # --------------------------------------------------------
        # IMPORT DAYS TEXT REPAIR
        # --------------------------------------------------------

        def sync_import_days_text(value, total_days):
            """
            Update a trailing N Days / N Dys value while preserving
            any meaningful prefix.
            """

            if not isinstance(value, str) or not value.strip():
                return value

            original = value.strip()

            match = re.match(
                r"^(.*?)\s+\d+\s*(?:days?|dys?)\s*$",
                original,
                re.IGNORECASE
            )

            if not match:
                return value

            prefix = match.group(1).strip()

            weekdays = {
                "monday", "tuesday", "wednesday", "thursday",
                "friday", "saturday", "sunday"
            }

            if prefix.lower() in weekdays:
                prefix = ""

            new_text = f"{total_days} Days"

            if prefix:
                return f"{prefix} {new_text}".strip()

            return new_text

        # --------------------------------------------------------
        # FETCH RECORDS WITH START DATES
        # Includes active and ended records.
        # --------------------------------------------------------

        timelines = collection.find({
            "start_date": {
                "$exists": True,
                "$ne": None
            }
        })

        for timeline in timelines:
            try:
                start_day = get_day(timeline.get("start_date"))

                if start_day is None:
                    skipped_count += 1
                    print(
                        "[PersonalTimeline] Invalid start_date; skipped: "
                        f"{timeline.get('_id')}"
                    )
                    continue

                raw_end = timeline.get("end_date")
                end_day = get_day(raw_end)

                if raw_end is not None and end_day is None:
                    skipped_count += 1
                    print(
                        "[PersonalTimeline] Invalid end_date; skipped: "
                        f"{timeline.get('_id')}"
                    )
                    continue

                # ------------------------------------------------
                # DETERMINE ACTIVE / ENDED STATUS
                # ------------------------------------------------

                if end_day is None:
                    is_ongoing = True
                    effective_end = max(today, start_day)

                elif end_day <= today:
                    is_ongoing = False
                    effective_end = max(end_day, start_day)

                else:
                    is_ongoing = True
                    effective_end = max(today, start_day)

                if start_day > effective_end:
                    skipped_count += 1
                    print(
                        "[PersonalTimeline] Start date after effective "
                        f"end date; skipped: {timeline.get('_id')}"
                    )
                    continue

                # ------------------------------------------------
                # CALCULATE DURATION FROM REAL DATES
                # ------------------------------------------------

                delta = relativedelta(effective_end, start_day)

                years = int(delta.years or 0)
                months = int(delta.months or 0)
                days = int(delta.days or 0)

                total_days = (effective_end - start_day).days

                duration_text = format_duration(
                    years,
                    months,
                    days
                )

                legacy_duration = format_import_duration(
                    years,
                    months,
                    days
                )

                # ------------------------------------------------
                # BASE FIELD UPDATES
                # ------------------------------------------------

                update_data = {
                    "duration_years": years,
                    "duration_months": months,
                    "duration_days": days,
                    "duration_total_days": total_days,
                    "duration_text": duration_text,
                    "is_ongoing": is_ongoing,
                    "status": "active" if is_ongoing else "ended",
                }

                # ------------------------------------------------
                # REPAIR EXISTING TEXT FIELDS
                # ------------------------------------------------

                text_fields = (
                    "title",
                    "display_name",
                )

                for field in text_fields:
                    old_value = timeline.get(field)

                    if not isinstance(old_value, str):
                        continue

                    if not old_value.strip():
                        continue

                    new_value = sync_text(
                        old_value,
                        legacy_duration
                    )

                    if new_value != old_value:
                        update_data[field] = new_value

                # ------------------------------------------------
                # UPDATE event_type_other, description AND notes
                # ------------------------------------------------

                for field in (
                    "event_type_other",
                    "description",
                    "notes",
                ):
                    old_value = timeline.get(field)

                    # Empty or null fields receive the current duration.
                    if not isinstance(old_value, str) or not old_value.strip():
                        update_data[field] = duration_text
                        continue

                    # Existing duration text is replaced with the
                    # newly calculated duration, avoiding duplicates.
                    new_value = sync_text(
                        old_value,
                        legacy_duration
                    )

                    if new_value != old_value:
                        update_data[field] = new_value

                # ------------------------------------------------
                # REPAIR IMPORT DAYS TEXT
                # ------------------------------------------------

                old_import_days = timeline.get("import_days_text")

                if isinstance(old_import_days, str):
                    new_import_days = sync_import_days_text(
                        old_import_days,
                        total_days
                    )

                    if new_import_days != old_import_days:
                        update_data["import_days_text"] = new_import_days

                # ------------------------------------------------
                # UPDATE CHANGED FIELDS ONLY
                # ------------------------------------------------

                changed = {
                    key: value
                    for key, value in update_data.items()
                    if timeline.get(key) != value
                }

                if not changed:
                    continue

                changed["updated_at"] = now

                result = collection.update_one(
                    {"_id": timeline["_id"]},
                    {"$set": changed}
                )

                if result.modified_count:
                    modified_count += 1

            except Exception as item_error:
                error_count += 1

                print(
                    "[PersonalTimeline] Record error "
                    f"{timeline.get('_id')}: {item_error}"
                )

        # --------------------------------------------------------
        # FINAL REPORT
        # --------------------------------------------------------

        print(
            "[PersonalTimeline] Finished | "
            f"Date={today} | "
            f"Modified={modified_count} | "
            f"Skipped={skipped_count} | "
            f"Errors={error_count}"
        )

        return modified_count

    except Exception as error:
        print(
            "[PersonalTimeline] Fatal error: "
            f"{error}"
        )
        return 0




@bp.route("/personal-timeline/export-sample", methods=["GET"])
@login_required
def export_personal_timeline_sample():
    """
    Export Personal Timeline data in the same structure as the
    provided sample:

    No | Name | React | Date B | Date E | Gaps | Days

    Notes:
    - Uses current logged-in user's ObjectId.
    - Ongoing records (end_date=None) use today's date dynamically.
    - Duration is recalculated during export.
    - Does not depend on stored duration fields.
    """

    from io import BytesIO
    from datetime import datetime, timezone
    from dateutil.relativedelta import relativedelta
    from openpyxl import Workbook
    from openpyxl.styles import (
        Font,
        Alignment,
        PatternFill,
        Border,
        Side
    )
    from flask import send_file
    from bson import ObjectId

    # ============================================================
    # CURRENT DATE
    # ============================================================

    today = datetime.now(timezone.utc).date()

    # ============================================================
    # CURRENT USER OBJECT ID
    # ============================================================

    try:
        user_id = ObjectId(str(current_user.id))
    except Exception as e:

        print(
            "PERSONAL TIMELINE EXPORT USER ID ERROR:",
            e
        )

        flash(
            "Unable to identify the current user.",
            "danger"
        )

        return redirect(
            request.referrer
            or url_for("main.personal_timeline")
        )

    # ============================================================
    # USER SCOPE
    # ============================================================

    query = {
        "user_id": user_id
    }

    # ============================================================
    # GET TIMELINE DATA
    # ============================================================

    try:

        timelines = list(
            mongo.db.personal_timeline.find(
                query
            ).sort(
                [
                    ("start_date", 1),
                    ("created_at", 1)
                ]
            )
        )

    except Exception as e:

        print(
            "PERSONAL TIMELINE EXPORT DATABASE ERROR:",
            e
        )

        flash(
            "Unable to load Personal Timeline data.",
            "danger"
        )

        return redirect(
            request.referrer
            or url_for("main.personal_timeline")
        )

    # ============================================================
    # HELPERS
    # ============================================================

    def get_date(value):

        if not value:
            return None

        # datetime
        if isinstance(value, datetime):

            if value.tzinfo is not None:

                value = value.astimezone(
                    timezone.utc
                )

            return value.date()

        # date
        if hasattr(value, "year") and hasattr(
            value,
            "month"
        ) and hasattr(
            value,
            "day"
        ):

            try:

                return value

            except Exception:

                return None

        return None

    # ============================================================
    # FORMAT DATE
    # ============================================================

    def format_date(value):

        if not value:
            return ""

        try:

            return value.strftime(
                "%d/%m/%Y"
            )

        except Exception:

            return ""

    # ============================================================
    # CALCULATE DURATION
    # ============================================================

    def calculate_duration(
        start_date,
        end_date=None
    ):

        if not start_date:

            return {
                "years": 0,
                "months": 0,
                "days": 0,
                "total_days": 0,
                "text": ""
            }

        start_day = get_date(
            start_date
        )

        # --------------------------------------------------------
        # END DATE
        # --------------------------------------------------------

        if end_date:

            end_day = get_date(
                end_date
            )

        else:

            # Ongoing event
            end_day = today

        # --------------------------------------------------------
        # INVALID DATE
        # --------------------------------------------------------

        if not start_day or not end_day:

            return {
                "years": 0,
                "months": 0,
                "days": 0,
                "total_days": 0,
                "text": ""
            }

        # --------------------------------------------------------
        # INVALID RANGE
        # --------------------------------------------------------

        if end_day < start_day:

            return {
                "years": 0,
                "months": 0,
                "days": 0,
                "total_days": 0,
                "text": ""
            }

        # --------------------------------------------------------
        # TOTAL DAYS
        # --------------------------------------------------------

        total_days = (
            end_day - start_day
        ).days

        # --------------------------------------------------------
        # RELATIVE DURATION
        # --------------------------------------------------------

        delta = relativedelta(
            end_day,
            start_day
        )

        years = int(
            delta.years or 0
        )

        months = int(
            delta.months or 0
        )

        days = int(
            delta.days or 0
        )

        # --------------------------------------------------------
        # DURATION TEXT
        # --------------------------------------------------------

        parts = []

        if years:

            parts.append(
                f"{years} "
                f"{'Yr' if years == 1 else 'Yrs'}"
            )

        if months:

            parts.append(
                f"{months} "
                f"{'Mnth' if months == 1 else 'Mnths'}"
            )

        parts.append(
            f"{days} "
            f"{'Day' if days == 1 else 'Days'}"
        )

        duration_text = " ".join(
            parts
        )

        return {
            "years": years,
            "months": months,
            "days": days,
            "total_days": total_days,
            "text": duration_text
        }

    # ============================================================
    # CREATE WORKBOOK
    # ============================================================

    workbook = Workbook()

    worksheet = workbook.active

    worksheet.title = (
        "Personal Timeline"
    )

    # ============================================================
    # HEADERS
    # ============================================================

    headers = [
        "No",
        "Name",
        "React",
        "Date B",
        "Date E",
        "Gaps",
        "Days"
    ]

    worksheet.append(
        headers
    )

    # ============================================================
    # HEADER STYLE
    # ============================================================

    header_fill = PatternFill(
        fill_type="solid",
        fgColor="06245F"
    )

    header_font = Font(
        bold=True,
        color="FFFFFF"
    )

    thin_border = Border(
        left=Side(
            style="thin",
            color="D9D9D9"
        ),
        right=Side(
            style="thin",
            color="D9D9D9"
        ),
        top=Side(
            style="thin",
            color="D9D9D9"
        ),
        bottom=Side(
            style="thin",
            color="D9D9D9"
        )
    )

    for cell in worksheet[1]:

        cell.fill = header_fill

        cell.font = header_font

        cell.alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

        cell.border = thin_border

    # ============================================================
    # NUMBERING
    # ============================================================

    number = 0

    # ============================================================
    # DATA
    # ============================================================

    for timeline in timelines:

        # --------------------------------------------------------
        # START DATE
        # --------------------------------------------------------

        start_date = get_date(
            timeline.get(
                "start_date"
            )
        )

        if not start_date:
            continue

        # --------------------------------------------------------
        # END DATE
        # --------------------------------------------------------

        end_date = get_date(
            timeline.get(
                "end_date"
            )
        )

        # --------------------------------------------------------
        # NAME
        # --------------------------------------------------------

        name = (
            timeline.get("title")
            or timeline.get("name")
            or ""
        )

        name = str(
            name
        ).strip()

        # --------------------------------------------------------
        # NUMBER
        # --------------------------------------------------------

        if name:

            number += 1

            display_number = number

        else:

            display_number = ""

        # --------------------------------------------------------
        # REACTION
        # --------------------------------------------------------

        reaction = (
            timeline.get(
                "reaction"
            )
            or ""
        )

        reaction = str(
            reaction
        ).strip()

        # --------------------------------------------------------
        # DURATION
        # --------------------------------------------------------

        duration = calculate_duration(
            start_date,
            end_date
        )

        # --------------------------------------------------------
        # DESCRIPTION
        # --------------------------------------------------------

        description = (
            timeline.get(
                "description"
            )
            or ""
        )

        description = str(
            description
        ).strip()

        # --------------------------------------------------------
        # NOTES
        # --------------------------------------------------------

        notes = (
            timeline.get(
                "notes"
            )
            or ""
        )

        notes = str(
            notes
        ).strip()

        # --------------------------------------------------------
        # STATUS
        # --------------------------------------------------------

        status = (
            timeline.get(
                "status"
            )
            or ""
        )

        status = str(
            status
        ).strip().lower()

        # ========================================================
        # GAPS
        # ========================================================

        if description:

            gaps = description

        elif notes:

            gaps = notes

        elif (
            not end_date
            and name
        ):

            gaps = (
                f"{name} "
                f"Life Stopped!..😒"
            )

        else:

            gaps = (
                duration["text"]
            )

        # ========================================================
        # DAYS
        # ========================================================

        if end_date:

            # ----------------------------------------------------
            # CLOSED / ENDED RECORD
            # ----------------------------------------------------

            days_text = (
                f"{duration['total_days']} Days"
            )

        else:

            # ----------------------------------------------------
            # ONGOING RECORD
            # ----------------------------------------------------

            if status == "ended":

                days_text = (
                    f"{name} Heartbroken😒"
                    if name
                    else "Heartbroken😒"
                )

            else:

                if name:

                    days_text = (
                        f"{name} "
                        f"{duration['total_days']} Days"
                    )

                else:

                    days_text = (
                        f"{duration['total_days']} Days"
                    )

        # ========================================================
        # APPEND ROW
        # ========================================================

        row = [
            display_number,
            name,
            reaction,
            format_date(
                start_date
            ),
            format_date(
                end_date
            ),
            gaps,
            days_text
        ]

        worksheet.append(
            row
        )

    # ============================================================
    # CELL STYLING
    # ============================================================

    for row in worksheet.iter_rows(
        min_row=2
    ):

        for cell in row:

            cell.border = thin_border

            cell.alignment = Alignment(
                vertical="center",
                wrap_text=True
            )

    # ============================================================
    # COLUMN ALIGNMENT
    # ============================================================

    for row in range(
        2,
        worksheet.max_row + 1
    ):

        # No
        worksheet.cell(
            row=row,
            column=1
        ).alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

        # React
        worksheet.cell(
            row=row,
            column=3
        ).alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

        # Date B
        worksheet.cell(
            row=row,
            column=4
        ).alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

        # Date E
        worksheet.cell(
            row=row,
            column=5
        ).alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

        # Days
        worksheet.cell(
            row=row,
            column=7
        ).alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

    # ============================================================
    # COLUMN WIDTHS
    # ============================================================

    widths = {
        "A": 8,
        "B": 24,
        "C": 12,
        "D": 15,
        "E": 15,
        "F": 38,
        "G": 32
    }

    for column, width in widths.items():

        worksheet.column_dimensions[
            column
        ].width = width

    # ============================================================
    # HEADER HEIGHT
    # ============================================================

    worksheet.row_dimensions[
        1
    ].height = 28

    # ============================================================
    # FREEZE HEADER
    # ============================================================

    worksheet.freeze_panes = "A2"

    # ============================================================
    # AUTO FILTER
    # ============================================================

    if worksheet.max_row >= 2:

        worksheet.auto_filter.ref = (
            f"A1:G{worksheet.max_row}"
        )

    # ============================================================
    # ROW HEIGHT
    # ============================================================

    for row in range(
        2,
        worksheet.max_row + 1
    ):

        worksheet.row_dimensions[
            row
        ].height = 30

    # ============================================================
    # SAVE TO MEMORY
    # ============================================================

    output = BytesIO()

    workbook.save(
        output
    )

    output.seek(0)

    # ============================================================
    # DOWNLOAD FILENAME
    # ============================================================

    filename = (
        "personal_timeline_sample_"
        f"{today.strftime('%Y-%m-%d')}.xlsx"
    )

    # ============================================================
    # SEND FILE
    # ============================================================

    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype=(
            "application/vnd.openxmlformats-"
            "officedocument.spreadsheetml.sheet"
        )
    )


@bp.route(
    "/personal-timeline/import",
    methods=["POST"]
)
@login_required
def import_personal_timeline():

    from datetime import datetime, timezone
    from dateutil.relativedelta import relativedelta
    from openpyxl import load_workbook
    from bson import ObjectId
    from uuid import uuid4
    import re

    # ============================================================
    # USER
    # ============================================================

    try:
        user_id = ObjectId(
            str(current_user.id)
        )

    except Exception as e:

        print(
            "PERSONAL TIMELINE IMPORT USER ID ERROR:",
            e
        )

        flash(
            "Unable to identify current user.",
            "danger"
        )

        return redirect(
            request.referrer
            or url_for(
                "main.personal_timeline"
            )
        )

    # ============================================================
    # FILE
    # ============================================================

    file = request.files.get("file")

    if not file or not file.filename:

        flash(
            "Please select an Excel file.",
            "danger"
        )

        return redirect(
            request.referrer
            or url_for(
                "main.personal_timeline"
            )
        )

    # ============================================================
    # FILE EXTENSION
    # ============================================================

    filename = (
        file.filename
        or ""
    ).strip().lower()

    if not filename.endswith(
        (
            ".xlsx",
            ".xlsm"
        )
    ):

        flash(
            "Please upload a valid Excel file (.xlsx or .xlsm).",
            "danger"
        )

        return redirect(
            request.referrer
            or url_for(
                "main.personal_timeline"
            )
        )

    # ============================================================
    # LOAD EXCEL
    # ============================================================

    try:

        wb = load_workbook(
            file,
            data_only=True
        )

        ws = wb.active

    except Exception as e:

        print(
            "PERSONAL TIMELINE IMPORT FILE ERROR:",
            e
        )

        flash(
            "Invalid Excel file.",
            "danger"
        )

        return redirect(
            request.referrer
            or url_for(
                "main.personal_timeline"
            )
        )

    # ============================================================
    # COUNTERS
    # ============================================================

    imported_count = 0
    skipped_count = 0
    duplicate_count = 0
    error_count = 0

    main_count = 0
    continuation_count = 0

    # ============================================================
    # IMPORT TIME
    # ============================================================

    import_time = now_eat().replace(
        tzinfo=None
    )

    # ============================================================
    # IMPORTANT:
    # TODAY IS CALCULATED ONCE FOR THE WHOLE IMPORT
    #
    # Example:
    # If today = 2026-10-06
    #
    # Excel Date E = 06/10/2026
    # => ongoing
    # => end_date = None
    # => status = active
    #
    # Excel Date E = 05/10/2026
    # => ended
    #
    # Excel Date E = 07/10/2026
    # => active/future
    # ============================================================

    today = now_eat().date()

    # ============================================================
    # IMPORT BATCH
    # ============================================================

    import_batch_id = str(
        uuid4()
    )

    # ============================================================
    # CLEAN TEXT
    # ============================================================

    def clean_text(value):

        if value is None:
            return ""

        text = str(value).strip()

        text = text.replace(
            "\r",
            " "
        )

        text = text.replace(
            "\n",
            " "
        )

        text = re.sub(
            r"\s+",
            " ",
            text
        )

        return text.strip()

    # ============================================================
    # NORMALIZE NUMBER
    # ============================================================

    def clean_number(value):

        if value is None:
            return ""

        try:

            if (
                isinstance(
                    value,
                    float
                )
                and value.is_integer()
            ):

                return str(
                    int(value)
                )

        except Exception:
            pass

        return clean_text(
            value
        )

    # ============================================================
    # PARSE DATE
    # ============================================================

    def parse_date(value):

        if value is None:
            return None

        # --------------------------------------------------------
        # DATETIME
        # --------------------------------------------------------

        if isinstance(
            value,
            datetime
        ):

            if value.tzinfo:

                try:

                    return (
                        value
                        .astimezone(
                            timezone.utc
                        )
                        .replace(
                            tzinfo=None
                        )
                    )

                except Exception:

                    return value.replace(
                        tzinfo=None
                    )

            return value.replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0
            )

        # --------------------------------------------------------
        # DATE-LIKE OBJECT
        # --------------------------------------------------------

        if (
            hasattr(value, "year")
            and hasattr(value, "month")
            and hasattr(value, "day")
        ):

            try:

                return datetime(
                    int(value.year),
                    int(value.month),
                    int(value.day)
                )

            except Exception:
                pass

        # --------------------------------------------------------
        # STRING
        # --------------------------------------------------------

        value = clean_text(
            value
        )

        if not value:
            return None

        # IMPORTANT:
        # DD/MM/YYYY IS CHECKED BEFORE MM/DD/YYYY
        #
        # Therefore:
        # 6/10/2026 = 06 October 2026
        # 5/10/2026 = 05 October 2026
        # 7/10/2026 = 07 October 2026
        # --------------------------------------------------------

        formats = [

            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M",

            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",

            "%Y-%m-%d",

            "%d/%m/%Y",
            "%d-%m-%Y",

            "%d/%m/%y",
            "%d-%m-%y",

            "%m/%d/%Y",
            "%m-%d-%Y",

            "%m/%d/%y",
            "%m-%d-%y",

        ]

        for fmt in formats:

            try:

                return datetime.strptime(
                    value,
                    fmt
                )

            except ValueError:
                continue

        return None

    # ============================================================
    # DATE ONLY
    # ============================================================

    def date_only(value):

        if not value:
            return None

        if isinstance(
            value,
            datetime
        ):

            return value.date()

        return value

    # ============================================================
    # CALCULATE DURATION
    # ============================================================

    def calculate_duration(
        start_date,
        end_date=None
    ):

        if not start_date:

            return {
                "years": 0,
                "months": 0,
                "days": 0,
                "total_days": 0,
                "text": ""
            }

        start_day = date_only(
            start_date
        )

        # --------------------------------------------------------
        # IMPORTANT:
        #
        # If end_date is None:
        # event is ongoing.
        #
        # Duration is calculated until TODAY.
        # --------------------------------------------------------

        if end_date:

            end_day = date_only(
                end_date
            )

        else:

            end_day = today

        # --------------------------------------------------------
        # INVALID RANGE
        # --------------------------------------------------------

        if not start_day:

            return {
                "years": 0,
                "months": 0,
                "days": 0,
                "total_days": 0,
                "text": ""
            }

        if end_day < start_day:

            return {
                "years": 0,
                "months": 0,
                "days": 0,
                "total_days": 0,
                "text": ""
            }

        # --------------------------------------------------------
        # TOTAL DAYS
        # --------------------------------------------------------

        total_days = (
            end_day - start_day
        ).days

        # --------------------------------------------------------
        # RELATIVE DELTA
        # --------------------------------------------------------

        delta = relativedelta(
            end_day,
            start_day
        )

        years = int(
            delta.years or 0
        )

        months = int(
            delta.months or 0
        )

        days = int(
            delta.days or 0
        )

        # --------------------------------------------------------
        # TEXT
        # --------------------------------------------------------

        parts = []

        if years:

            parts.append(
                f"{years} "
                f"{'Year' if years == 1 else 'Years'}"
            )

        if months:

            parts.append(
                f"{months} "
                f"{'Month' if months == 1 else 'Months'}"
            )

        # Always show days

        parts.append(
            f"{days} "
            f"{'Day' if days == 1 else 'Days'}"
        )

        return {

            "years": years,

            "months": months,

            "days": days,

            "total_days": total_days,

            "text": " ".join(
                parts
            )

        }

    # ============================================================
    # EXTRACT PERSON NAME
    # ============================================================

    def extract_person_name(
        text
    ):

        text = clean_text(
            text
        )

        if not text:
            return ""

        text = re.sub(
            r"^[\s\-\–\—:;,]+",
            "",
            text
        ).strip()

        patterns = [

            r"^(.*?)\s+Heartbroken",

            r"^(.*?)\s+Life\s+Stopped",

            r"^(.*?)\s+Life\s+Stoped",

            r"^(.*?)\s+Relationships?\s+Stopped",

            r"^(.*?)\s+Relationshps?\s+Stoped",

            r"^(.*?)\s+Relationship\s+Stopped",

            r"^(.*?)\s+Relationshps?\s+Seens?\s+Stop",

        ]

        for pattern in patterns:

            match = re.search(
                pattern,
                text,
                flags=re.IGNORECASE
            )

            if match:

                name = clean_text(
                    match.group(1)
                )

                if name:
                    return name

        return ""

    # ============================================================
    # EVENT TYPE
    # ============================================================

    def detect_event_type(
        description="",
        title="",
        reaction=""
    ):

        combined = " ".join(
            [
                clean_text(description),
                clean_text(title),
                clean_text(reaction)
            ]
        ).lower()

        if (
            "recontact" in combined
            or "re-contact" in combined
        ):

            return "recontact"

        if (
            "heartbroken" in combined
            or "stopped" in combined
            or "stoped" in combined
            or "relationship" in combined
            or "relationshps" in combined
        ):

            return "other"

        return "other"

    # ============================================================
    # CATEGORY
    # ============================================================

    def detect_category(
        title="",
        description="",
        reaction=""
    ):

        return "personal"

    # ============================================================
    # HEADERS
    # ============================================================

    headers = []

    for cell in ws[1]:

        headers.append(
            clean_text(
                cell.value
            ).lower()
        )

    # ============================================================
    # FIND COLUMN
    # ============================================================

    def find_column(
        *names
    ):

        normalized_names = [

            clean_text(
                name
            ).lower()

            for name in names

        ]

        for name in normalized_names:

            if name in headers:

                return headers.index(
                    name
                )

        return None

    # ============================================================
    # COLUMN INDEXES
    # ============================================================

    no_index = find_column(
        "no",
        "#",
        "number",
        "event no",
        "event number"
    )

    name_index = find_column(
        "name",
        "person",
        "title"
    )

    reaction_index = find_column(
        "react",
        "reaction"
    )

    date_b_index = find_column(
        "date b",
        "date begin",
        "start date",
        "start_date",
        "date start"
    )

    date_e_index = find_column(
        "date e",
        "date end",
        "end date",
        "end_date"
    )

    gaps_index = find_column(
        "gaps",
        "gap",
        "description",
        "notes",
        "note"
    )

    days_index = find_column(
        "days",
        "duration"
    )

    # ============================================================
    # REQUIRED COLUMNS
    # ============================================================

    if (
        name_index is None
        or reaction_index is None
        or date_b_index is None
    ):

        flash(
            (
                "Invalid Personal Timeline Excel format. "
                "Required columns: Name, React, Date B."
            ),
            "danger"
        )

        return redirect(
            request.referrer
            or url_for(
                "main.personal_timeline"
            )
        )

    # ============================================================
    # CURRENT GROUP STATE
    # ============================================================

    current_group_id = None

    current_parent_title = ""

    current_main_number = 0

    current_excel_no = ""

    current_group_order = 0

    current_main_reaction = ""

    current_main_category = "personal"

    current_main_event_type = "other"

    # ============================================================
    # SAFE CELL
    # ============================================================

    def get_value(
        row,
        index
    ):

        if index is None:
            return None

        if index >= len(row):
            return None

        return row[index]

    # ============================================================
    # PROCESS ROWS
    # ============================================================

    for row_number, row in enumerate(
        ws.iter_rows(
            min_row=2,
            values_only=True
        ),
        start=2
    ):

        try:

            # ====================================================
            # RAW VALUES
            # ====================================================

            raw_no = get_value(
                row,
                no_index
            )

            raw_name = get_value(
                row,
                name_index
            )

            raw_reaction = get_value(
                row,
                reaction_index
            )

            raw_date_b = get_value(
                row,
                date_b_index
            )

            raw_date_e = get_value(
                row,
                date_e_index
            )

            raw_gaps = get_value(
                row,
                gaps_index
            )

            raw_days = get_value(
                row,
                days_index
            )

            # ====================================================
            # NORMALIZE
            # ====================================================

            excel_no = clean_number(
                raw_no
            )

            title = clean_text(
                raw_name
            )

            reaction = clean_text(
                raw_reaction
            )

            description = clean_text(
                raw_gaps
            )

            days_value = clean_text(
                raw_days
            )

            # ====================================================
            # COMPLETELY EMPTY ROW
            # ====================================================

            if not any(
                [
                    excel_no,
                    title,
                    reaction,
                    raw_date_b,
                    raw_date_e,
                    description,
                    days_value
                ]
            ):

                skipped_count += 1

                continue

            # ====================================================
            # START DATE
            # ====================================================

            start_date = parse_date(
                raw_date_b
            )

            if not start_date:

                print(
                    (
                        "[PersonalTimeline] "
                        f"Row {row_number}: "
                        f"Invalid Date B = "
                        f"{raw_date_b!r}"
                    )
                )

                skipped_count += 1

                continue

            # ====================================================
            # RAW END DATE
            # ====================================================

            raw_end_date = parse_date(
                raw_date_e
            )

            # ====================================================
            # VERY IMPORTANT END-DATE RULE
            #
            # If Excel Date E is TODAY:
            #
            #     end_date = None
            #     status = active
            #
            # This means the event is still ongoing.
            #
            # Example:
            #
            # Excel:
            # 20/12/2024 -> 06/10/2026
            #
            # Today:
            # 06/10/2026
            #
            # Stored:
            # start_date = 2024-12-20
            # end_date   = None
            # status      = active
            #
            # Duration = calculated until today.
            # ====================================================

            end_date = raw_end_date

            if end_date:

                end_day = end_date.date()

                # ------------------------------------------------
                # TODAY = ONGOING
                # ------------------------------------------------

                if end_day == today:

                    end_date = None

                # ------------------------------------------------
                # FUTURE END DATE
                #
                # Keep it because it really ends in future.
                # ------------------------------------------------

                elif end_day > today:

                    end_date = end_date

                # ------------------------------------------------
                # PAST END DATE
                #
                # Keep original end date.
                # ------------------------------------------------

                else:

                    end_date = end_date

            # ====================================================
            # IMPORTANT CLASSIFICATION
            #
            # MAIN EVENT:
            # Name OR Excel No
            #
            # CONTINUATION:
            # Name empty + No empty
            # ====================================================

            is_main_event = bool(
                title
                or excel_no
            )

            is_continuation = not is_main_event

            # ====================================================
            # CONTINUATION WITHOUT PARENT
            # ====================================================

            if (
                is_continuation
                and not current_group_id
            ):

                print(
                    (
                        "[PersonalTimeline] "
                        f"Row {row_number}: "
                        "Continuation before main event; skipped."
                    )
                )

                skipped_count += 1

                continue

            # ====================================================
            # MAIN EVENT
            # ====================================================

            if is_main_event:

                # ------------------------------------------------
                # MAIN COUNT
                # ------------------------------------------------

                main_count += 1

                current_main_number = (
                    main_count
                )

                # ------------------------------------------------
                # NEW GROUP
                # ------------------------------------------------

                current_group_id = str(
                    uuid4()
                )

                current_group_order = 0

                # ------------------------------------------------
                # PARENT
                # ------------------------------------------------

                current_parent_title = (
                    title
                    or f"Timeline Event {main_count}"
                )

                # ------------------------------------------------
                # EXCEL NUMBER
                # ------------------------------------------------

                current_excel_no = (
                    excel_no
                )

                # ------------------------------------------------
                # MAIN META
                # ------------------------------------------------

                current_main_reaction = (
                    reaction
                )

                current_main_category = (
                    detect_category(
                        title=title,
                        description=description,
                        reaction=reaction
                    )
                )

                current_main_event_type = (
                    detect_event_type(
                        description=description,
                        title=title,
                        reaction=reaction
                    )
                )

                # ------------------------------------------------
                # MAIN DISPLAY
                # ------------------------------------------------

                display_name = (
                    title
                    or current_parent_title
                )

                parent_title = (
                    current_parent_title
                )

                group_order = 0

            # ====================================================
            # CONTINUATION
            # ====================================================

            else:

                continuation_count += 1

                # ------------------------------------------------
                # EXTRACT PERSON NAME
                # ------------------------------------------------

                extracted_name = (
                    extract_person_name(
                        description
                    )
                )

                # ------------------------------------------------
                # PARENT MUST REMAIN MAIN EVENT
                # ------------------------------------------------

                parent_title = (
                    current_parent_title
                )

                # ------------------------------------------------
                # GROUP ORDER
                # ------------------------------------------------

                current_group_order += 1

                group_order = (
                    current_group_order
                )

                # ------------------------------------------------
                # CONTINUATION TITLE EMPTY
                # ------------------------------------------------

                display_name = ""

            # ====================================================
            # EVENT TYPE
            # ====================================================

            if is_continuation:

                event_type = (
                    detect_event_type(
                        description=description,
                        title="",
                        reaction=reaction
                    )
                )

            else:

                event_type = (
                    current_main_event_type
                )

            # ====================================================
            # CATEGORY
            # ====================================================

            category = (
                current_main_category
                or "personal"
            )

            # ====================================================
            # STATUS
            #
            # IMPORTANT:
            #
            # end_date == None
            # => ACTIVE
            #
            # end_date < today
            # => ENDED
            #
            # end_date > today
            # => ACTIVE
            # ====================================================

            if end_date is None:

                status = "active"

            else:

                end_day = end_date.date()

                if end_day < today:

                    status = "ended"

                else:

                    status = "active"

            # ====================================================
            # DURATION
            #
            # If ongoing:
            # calculate_duration(..., None)
            # => TODAY
            #
            # If ended:
            # calculate_duration(..., actual end)
            # ====================================================

            duration = calculate_duration(
                start_date,
                end_date
            )

            # ====================================================
            # EVENT TYPE OTHER
            # ====================================================

            event_type_other = None

            if event_type == "other":

                event_type_other = (
                    description
                    or None
                )

            # ====================================================
            # DUPLICATE CHECK
            # ====================================================

            duplicate_query = {

                "user_id": user_id,

                "title": (
                    title
                    if is_main_event
                    else ""
                ),

                "parent_title": (
                    parent_title
                ),

                "reaction": (
                    reaction
                ),

                "start_date": (
                    start_date
                ),

                "end_date": (
                    end_date
                ),

                "description": (
                    description
                ),

                "is_continuation": (
                    is_continuation
                )

            }

            exists = (
                mongo.db.personal_timeline.find_one(
                    duplicate_query
                )
            )

            if exists:

                duplicate_count += 1

                continue

            # ====================================================
            # DOCUMENT
            # ====================================================

            document = {

                # =================================================
                # USER
                # =================================================

                "user_id": user_id,

                # =================================================
                # MAIN TITLE
                # =================================================

                "title": (
                    title
                    if is_main_event
                    else ""
                ),

                # =================================================
                # DISPLAY NAME
                # =================================================

                "display_name": (
                    display_name
                ),

                # =================================================
                # PARENT TITLE
                # =================================================

                "parent_title": (
                    parent_title
                ),

                # =================================================
                # GROUP
                # =================================================

                "timeline_group_id": (
                    current_group_id
                ),

                # =================================================
                # CONTINUATION
                # =================================================

                "is_continuation": (
                    is_continuation
                ),

                # =================================================
                # GROUP ORDER
                # =================================================

                "group_order": (
                    group_order
                ),

                # =================================================
                # MAIN NUMBER
                # =================================================

                "main_number": (
                    current_main_number
                ),

                # =================================================
                # EXCEL NUMBER
                # =================================================

                "excel_no": (
                    excel_no
                ),

                # =================================================
                # CATEGORY
                # =================================================

                "category": (
                    category
                ),

                # =================================================
                # EVENT TYPE
                # =================================================

                "event_type": (
                    event_type
                ),

                # =================================================
                # EVENT TYPE OTHER
                # =================================================

                "event_type_other": (
                    event_type_other
                ),

                # =================================================
                # REACTION
                # =================================================

                "reaction": (
                    reaction
                ),

                # =================================================
                # START DATE
                # =================================================

                "start_date": (
                    start_date
                ),

                # =================================================
                # END DATE
                #
                # TODAY => None
                # =================================================

                "end_date": (
                    end_date
                ),

                # =================================================
                # STATUS
                # =================================================

                "status": (
                    status
                ),

                # =================================================
                # DESCRIPTION
                # =================================================

                "description": (
                    description
                ),

                # =================================================
                # NOTES
                # =================================================

                "notes": "",

                # =================================================
                # DURATION
                # =================================================

                "duration_years": (
                    duration["years"]
                ),

                "duration_months": (
                    duration["months"]
                ),

                "duration_days": (
                    duration["days"]
                ),

                "duration_total_days": (
                    duration["total_days"]
                ),

                "duration_text": (
                    duration["text"]
                ),

                # =================================================
                # IMPORT INFORMATION
                # =================================================

                "source": "import",

                "import_batch": (
                    import_batch_id
                ),

                "imported_at": (
                    import_time
                ),

                "created_at": (
                    import_time
                ),

                "updated_at": (
                    import_time
                ),

                # =================================================
                # EXCEL ROW
                # =================================================

                "import_row_number": (
                    row_number
                )

            }

            # ====================================================
            # ORIGINAL EXCEL DAYS
            # ====================================================

            if days_value:

                document[
                    "import_days_text"
                ] = days_value

            # ====================================================
            # ORIGINAL EXCEL NUMBER
            # ====================================================

            if excel_no:

                document[
                    "import_excel_no"
                ] = excel_no

            # ====================================================
            # EXTRACTED PERSON NAME
            # ====================================================

            if is_continuation:

                extracted_name = (
                    extract_person_name(
                        description
                    )
                )

                if extracted_name:

                    document[
                        "extracted_person_name"
                    ] = extracted_name

            # ====================================================
            # ADD ONGOING FLAG
            #
            # This makes it easy for the template/API to know
            # that the Excel end date was converted to ongoing.
            # ====================================================

            document[
                "is_ongoing"
            ] = (
                end_date is None
            )

            # ====================================================
            # INSERT
            # ====================================================

            mongo.db.personal_timeline.insert_one(
                document
            )

            imported_count += 1

        except Exception as e:

            print(
                (
                    "[PersonalTimeline] "
                    f"IMPORT ERROR ROW {row_number}:"
                ),
                e
            )

            error_count += 1

            continue

    # ============================================================
    # CREATE INDEXES
    # ============================================================

    try:

        mongo.db.personal_timeline.create_index(
            [
                ("user_id", 1),
                ("start_date", -1)
            ]
        )

        mongo.db.personal_timeline.create_index(
            [
                ("user_id", 1),
                ("timeline_group_id", 1),
                ("group_order", 1)
            ]
        )

        mongo.db.personal_timeline.create_index(
            [
                ("user_id", 1),
                ("main_number", 1)
            ]
        )

        mongo.db.personal_timeline.create_index(
            [
                ("user_id", 1),
                ("status", 1),
                ("end_date", 1)
            ]
        )

        mongo.db.personal_timeline.create_index(
            [
                ("user_id", 1),
                ("is_ongoing", 1)
            ]
        )

    except Exception as e:

        print(
            "PERSONAL TIMELINE INDEX ERROR:",
            e
        )

    # ============================================================
    # FLASH
    # ============================================================

    flash(
        (
            "Personal Timeline Import Completed ✅ | "
            f"Imported: {imported_count} | "
            f"Main Events: {main_count} | "
            f"Continuations: {continuation_count} | "
            f"Skipped: {skipped_count} | "
            f"Duplicates: {duplicate_count} | "
            f"Errors: {error_count}"
        ),
        "success"
    )

    # ============================================================
    # REDIRECT
    # ============================================================

    return redirect(
        url_for(
            "main.personal_timeline"
        )
    )







@bp.route(
    "/personal-timeline/delete-all",
    methods=["POST"]
)
@login_required
def delete_all_personal_timeline():

    from bson import ObjectId

    # ============================================================
    # CURRENT USER
    # ============================================================

    try:
        user_id = ObjectId(
            str(current_user.id)
        )

    except Exception as e:

        print(
            "PERSONAL TIMELINE DELETE ALL USER ID ERROR:",
            e
        )

        flash(
            "Unable to identify current user.",
            "danger"
        )

        return redirect(
            request.referrer
            or url_for("main.personal_timeline")
        )

    # ============================================================
    # DELETE ONLY CURRENT USER'S RECORDS
    # ============================================================

    try:

        uid_string = str(current_user.id)
        ownership_query = {
            "$or": [
                {"user_id": user_id},
                {"user_id": uid_string},
                {"user_id_str": uid_string},
            ]
        }

        result = mongo.db.personal_timeline.delete_many(
            ownership_query
        )

        deleted_count = result.deleted_count

        # ========================================================
        # RESULT
        # ========================================================

        if deleted_count > 0:

            flash(
                (
                    "All Personal Timeline records deleted "
                    f"successfully. "
                    f"Deleted: {deleted_count}"
                ),
                "success"
            )

        else:

            flash(
                "No Personal Timeline records found to delete.",
                "info"
            )

    except Exception as e:

        print(
            "PERSONAL TIMELINE DELETE ALL ERROR:",
            e
        )

        flash(
            (
                "Failed to delete Personal Timeline records. "
                "Please try again."
            ),
            "danger"
        )

    # ============================================================
    # REDIRECT
    # ============================================================

    return redirect(
        url_for(
            "main.personal_timeline"
        )
    )






# ============================================================
# YEARLY RATE: AUTOMATIC HISTORICAL + CURRENT YEAR SYNC
# Financial year: October 10 -> October 10
# ============================================================


# ============================================================
# YEARLY RATE HELPER — FULL VERSION
# Target user: 6a3fb30b7e3a09592080f815
# Financial year: October 10 -> October 10
# Timezone: Africa/Mogadishu
# ============================================================

import math
import re
from datetime import datetime, date, time, timezone, timedelta
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.decimal128 import Decimal128

# Change this import if your Mongo extension is elsewhere.


# ============================================================
# CONFIGURATION
# ============================================================

YEARLY_RATE_TZ = ZoneInfo("Africa/Mogadishu")

YEARLY_RATE_START = date(2021, 10, 10)

YEARLY_RATE_USER_ID = "6a3fb30b7e3a09592080f815"

YEARLY_RATE_USER_OBJECT_ID = ObjectId(
       YEARLY_RATE_USER_ID
)


# Verified previous-year closing breakdown:
# Total $306 = $300 savings + $6 cash.
YEARLY_RATE_HISTORY = {
       "2021 ~ 2022": {
           "total_gained": 2577.10,
           "total_send": 2553.75,
           "personal_exp": 1603.50,
           "total_free": 399.25,
           "total_transport": 96.75,
           "personal_use": 174.00,
           "total_mb": 248.25,
           "total_currence": 32.00,
           "total_rest": 23.35,
       },
       "2022 ~ 2023": {
           "total_gained": 2150.45,
           "total_send": 2148.20,
           "personal_exp": 1491.70,
           "total_free": 266.50,
           "total_transport": 111.75,
           "personal_use": 112.75,
           "total_mb": 157.00,
           "total_currence": 8.50,
           "total_rest": 2.25,
       },
       "2023 ~ 2024": {
           "total_gained": 2080.00,
           "total_send": 2080.00,
           "personal_exp": 1082.50,
           "total_free": 548.50,
           "total_transport": 168.25,
           "personal_use": 155.75,
           "total_mb": 123.00,
           "total_currence": 2.00,
           "total_rest": 0.00,
       },
       "2024 ~ 2025": {
           "total_gained": 1368.45,
           "total_send": 1218.45,
           "personal_exp": 908.00,
           "total_free": 145.00,
           "total_transport": 58.50,
           "personal_use": 73.85,
           "total_mb": 32.10,
           "total_currence": 1.00,
           "total_rest": 150.00,
       },
       "2025 ~ 2026": {
           "total_gained": 759.60,
           "total_send": 459.60,
           "personal_exp": 40.00,
           "total_free": 404.45,
           "total_transport": 3.10,
           "personal_use": 5.90,
           "total_mb": 6.40,
           "total_currence": 0.00,

           # Closing balance is $306 = $6 cash + $300 savings.
           # Only the $6 cash is carried into the next year's opening cash.
           "cash_rest": 0.00,
           "saving_balance": 300.00,
           "total_balance": 300.00,
           "total_rest": 300.00,
       },
}


# ============================================================
# 1. BASIC HELPERS
# ============================================================

def _yr_money(value):
       """Safely normalize a monetary value to two decimal places."""
       try:
           if isinstance(value, str):
               value = (
                   value.replace(",", "")
                   .replace("$", "")
                   .strip()
               )

           result = float(value or 0)

           if not math.isfinite(result):
               return 0.00

           return round(result, 2)

       except (TypeError, ValueError, OverflowError):
           return 0.00


def _yr_now():
       return datetime.now(timezone.utc)


def _yr_normalize_text(value):
       value = str(value or "").strip().lower()
       value = value.replace("-", " ")
       value = value.replace("_", " ")
       value = value.replace("/", " ")

       return re.sub(r"\s+", " ", value)


def _yr_as_date(value):
       """Convert common Mongo/Python date formats to Mogadishu date."""
       if value is None or value == "":
           return None

       if isinstance(value, datetime):
           if value.tzinfo is None:
               value = value.replace(tzinfo=timezone.utc)

           return value.astimezone(YEARLY_RATE_TZ).date()

       if isinstance(value, date):
           return value

       if isinstance(value, str):
           value = value.strip()

           if not value:
               return None

           formats = (
               "%Y-%m-%d",
               "%d/%m/%Y",
               "%m/%d/%Y",
               "%Y/%m/%d",
               "%d-%m-%Y",
               "%B %d, %Y",
           )

           for fmt in formats:
               try:
                   return datetime.strptime(value, fmt).date()
               except ValueError:
                   pass

           try:
               parsed = datetime.fromisoformat(
                   value.replace("Z", "+00:00")
               )

               if parsed.tzinfo is None:
                   parsed = parsed.replace(tzinfo=timezone.utc)

               return parsed.astimezone(YEARLY_RATE_TZ).date()

           except (ValueError, TypeError, OverflowError):
               return None

       return None


def _yr_date_datetime(value):
       """
       Store financial-year boundary dates at UTC midnight so UTC-based
       clients do not display October 10 as October 9.

       Financial calculations still use date values and the half-open
       interval [start, end), so the next October 10 is the boundary,
       not an extra day of transactions.
       """
       value = _yr_as_date(value)

       if value is None:
           raise ValueError("Invalid financial-year date.")

       return datetime.combine(
           value,
           time.min,
           tzinfo=timezone.utc,
       )


def _yr_financial_start(value):
       """Financial year starts on October 10."""
       value = _yr_as_date(value)

       if value is None:
           return None

       boundary = date(value.year, 10, 10)

       if value >= boundary:
           return boundary

       return date(value.year - 1, 10, 10)


def _yr_next_year(start):
       start = _yr_financial_start(start)

       if start is None:
           raise ValueError("Invalid financial-year start.")

       return date(start.year + 1, 10, 10)


def _yr_year_label(start):
       start = _yr_financial_start(start)

       if start is None:
           raise ValueError("Invalid financial-year start.")

       return f"{start.year} ~ {start.year + 1}"


def _yr_user_ids(user_id=None):
    """Return string/ObjectId variants for one user's records only."""
    if user_id is None:
        user_id = YEARLY_RATE_USER_ID
    requested = str(user_id).strip()
    if not requested:
        raise ValueError("A valid user_id is required.")
    ids = [requested]
    if ObjectId.is_valid(requested):
        oid = ObjectId(requested)
        if oid not in ids:
            ids.append(oid)
    return ids


def _yr_is_target_user(user_id):
    """True only for the account whose historical data was imported."""
    return str(user_id or "").strip() == YEARLY_RATE_USER_ID


def _yr_get_user_created_date(user_id):
    """Find a user's registration date without mixing another user's data."""
    requested = str(user_id or "").strip()
    if not requested:
        return None

    ids = _yr_user_ids(requested)
    # Flask apps commonly use `users`; other supported names are safe fallbacks.
    for collection_name in ("users", "user", "accounts", "user_accounts"):
        try:
            collection = mongo.db[collection_name]
            user_doc = collection.find_one({"_id": {"$in": ids}})
            if not user_doc:
                user_doc = collection.find_one({"user_id": {"$in": ids}})
            if not user_doc:
                continue

            for field in (
                "created_at", "date_created", "registered_at",
                "registration_date", "date_registered", "created_on",
                "created", "joined_at", "date_joined", "register_date",
            ):
                created = _yr_as_date(user_doc.get(field))
                if created:
                    return created

            # Mongo ObjectId includes the account document's creation timestamp.
            document_id = user_doc.get("_id")
            if isinstance(document_id, ObjectId):
                return _yr_as_date(document_id.generation_time)
        except Exception:
            # A missing collection should not prevent the report from loading.
            continue

    # If the user collection lookup is unavailable, ObjectId's timestamp is a
    # better registration-date fallback than incorrectly using old global data.
    if ObjectId.is_valid(requested):
        try:
            return _yr_as_date(ObjectId(requested).generation_time)
        except Exception:
            pass
    return None


def _yr_user_year_start(year, user_id):
    """Return a user's annual boundary; imported target remains Oct 10."""
    if _yr_is_target_user(user_id):
        return date(int(year), 10, 10)

    created = _yr_get_user_created_date(user_id)
    if not created:
        return date(int(year), 10, 10)

    # A Feb 29 registration anniversary becomes Feb 28 in non-leap years.
    month, day = created.month, created.day
    try:
        return date(int(year), month, day)
    except ValueError:
        return date(int(year), 2, 28)


def _yr_financial_start_for_user(value, user_id):
    """Calculate the current period start for this specific user's anniversary."""
    value = _yr_as_date(value)
    if value is None:
        return None

    boundary = _yr_user_year_start(value.year, user_id)
    if value >= boundary:
        return boundary
    return _yr_user_year_start(value.year - 1, user_id)


def _yr_next_year_for_user(start, user_id):
    start = _yr_as_date(start)
    if start is None:
        raise ValueError("Invalid financial-year start.")
    return _yr_user_year_start(start.year + 1, user_id)


def _yr_year_label_for_user(start, user_id):
    start = _yr_financial_start_for_user(start, user_id)
    if start is None:
        raise ValueError("Invalid financial-year start.")
    return f"{start.year} ~ {start.year + 1}"


def _yr_is_active_document(document):
       status = document.get("status")

       if status is False:
           return False

       status = _yr_normalize_text(status)

       return status not in {
           "deleted",
           "cancelled",
           "canceled",
           "void",
           "inactive",
           "archived",
       }


# ============================================================
# 2. TRANSACTION CLASSIFICATION
# ============================================================

def _yr_category_key(transaction):
       fields = (
           "category",
           "item",
           "description",
           "note",
           "title",
           "name",
           "account_type",
           "destination",
           "source",
           "transfer_type",
           "payment_method",
       )

       return " ".join(
           _yr_normalize_text(transaction.get(field))
           for field in fields
           if transaction.get(field) not in (None, "")
       )


def _yr_transaction_type(transaction):
       raw = (
           transaction.get("transaction_type")
           or transaction.get("transactionType")
           or transaction.get("type")
           or transaction.get("flow")
           or transaction.get("kind")
           or ""
       )

       value = _yr_normalize_text(raw).replace(" ", "_")

       income_types = {
           "income",
           "in",
           "gained",
           "gain",
           "earning",
           "earnings",
           "received",
           "credit",
           "revenue",
           "money_in",
           "cash_in",
           "income_received",
           "money_received",
       }

       expense_types = {
           "expense",
           "expenses",
           "out",
           "send",
           "sent",
           "spent",
           "payment",
           "debit",
           "money_out",
           "cash_out",
           "purchase",
           "money_sent",
           "expense_paid",
       }

       if value in income_types:
           return "income"

       if value in expense_types:
           return "expense"

       for key in (
           "is_income",
           "income",
           "is_expense",
           "expense",
       ):
           flag = transaction.get(key)

           if (
               flag is True
               or str(flag or "").strip().lower()
               in {"true", "yes", "1"}
           ):
               if key in {"is_income", "income"}:
                   return "income"

               return "expense"

       return None


def _yr_savings_transfer_direction(transaction):
       """
       Return:
           to_savings
           from_savings
           transfer
           None
       """
       flag_keys = (
           "is_savings_transfer",
           "is_saving_transfer",
           "savings_transfer",
           "saving_transfer",
           "is_transfer",
       )

       explicit = any(
           transaction.get(key) is True
           or str(transaction.get(key) or "").strip().lower()
           in {"true", "yes", "1"}
           for key in flag_keys
       )

       raw_type = _yr_normalize_text(
           transaction.get("transaction_type")
           or transaction.get("transactionType")
           or transaction.get("type")
           or transaction.get("flow")
           or transaction.get("transfer_type")
           or ""
       )

       combined = (
           raw_type.replace("_", " ").replace("-", " ")
           + " "
           + _yr_category_key(transaction)
       ).strip()

       to_terms = (
           "transfer to savings",
           "transfer to saving",
           "to savings",
           "to saving",
           "saving deposit",
           "savings deposit",
           "deposit to savings",
           "deposit to saving",
           "add to savings",
           "add to saving",
           "lacag kayd",
           "lacagta kaydka",
           "u wareejiyay kayd",
           "u wareejiyay savings",
           "loo wareejiyay savings",
           "ku shub kayd",
           "kayd geli",
       )

       from_terms = (
           "transfer from savings",
           "transfer from saving",
           "from savings",
           "from saving",
           "savings withdrawal",
           "saving withdrawal",
           "withdraw from savings",
           "withdraw from saving",
           "take from savings",
           "kala baxay kayd",
           "kayd kala baxay",
           "kayd laga saaray",
           "kayd kasoo baxay",
       )

       # Generic "deposit"/"withdrawal" is a savings transfer only when
       # the same transaction explicitly mentions a savings account/kayd.
       savings_context = any(
           term in combined
           for term in ("savings", "saving", "kayd", "kaydka")
       )
       if savings_context and any(
           term in combined
           for term in ("deposit", "deposited", "deposite", "dhig", "ku shub")
       ):
           return "to_savings"

       if savings_context and any(
           term in combined
           for term in ("withdrawal", "withdraw", "withdrawn", "bax", "kala baxay")
       ):
           return "from_savings"

       if any(term in combined for term in to_terms):
           return "to_savings"

       if any(term in combined for term in from_terms):
           return "from_savings"

       transfer_types = {
           "saving",
           "savings",
           "saving transfer",
           "savings transfer",
           "transfer",
           "transfer to saving",
           "transfer to savings",
           "transfer from saving",
           "transfer from savings",
           "saving deposit",
           "savings deposit",
           "saving withdrawal",
           "savings withdrawal",
       }

       normalized_type = raw_type.replace("_", " ").replace("-", " ")

       if normalized_type in transfer_types or explicit:
           return "transfer"

       return None


def _yr_is_savings_transfer(transaction):
       return (
           _yr_savings_transfer_direction(transaction) is not None
       )


def _yr_expense_bucket(transaction):
       text = _yr_category_key(transaction)

       rules = (
           (
               "total_transport",
               (
                   "transport",
                   "gaadiid",
                   "taxi",
                   "bus",
                   "fuel",
                   "shidaal",
                   "safar",
                   "fare",
               ),
           ),
           (
               "total_mb",
               (
                   "internet",
                   "data bundle",
                   "mobile data",
                   "total mb",
                   "xirmo internet",
                   "airtime",
               ),
           ),
           (
               "total_currence",
               (
                   "currency",
                   "currence",
                   "exchange",
                   "sarif",
                   "exchange rate",
               ),
           ),
           (
               "total_free",
               (
                   "free",
                   "gift",
                   "hadiyad",
                   "donation",
                   "charity",
               ),
           ),
           (
               "personal_use",
               (
                   "personal use",
                   "isticmaal shaqsi",
                   "personal usage",
               ),
           ),
           (
               "personal_exp",
               (
                   "personal expense",
                   "personal exp",
                   "shaqsi",
                   "personal",
               ),
           ),
       )

       for bucket, keywords in rules:
           if any(keyword in text for keyword in keywords):
               return bucket

       return None


# ============================================================
# 3. LOAD USER TRANSACTIONS
# ============================================================

def _yr_get_transactions(user_id=YEARLY_RATE_USER_ID):
       user_ids = _yr_user_ids(user_id)

       cursor = mongo.db.transactions.find({
           "user_id": {"$in": user_ids}
       })

       result = []

       for raw_document in cursor:
           transaction = dict(raw_document)

           if not _yr_is_active_document(transaction):
               continue

           tx_date = _yr_as_date(transaction.get("date"))

           if tx_date is None:
               tx_date = _yr_as_date(
                   transaction.get("transaction_date")
               )

           if tx_date is None:
               tx_date = _yr_as_date(
                   transaction.get("created_at")
               )

           if tx_date is None:
               continue

           amount = transaction.get(
               "amount",
               transaction.get(
                   "value",
                   transaction.get("total", 0),
               ),
           )

           transaction["_yr_date"] = tx_date
           transaction["_yr_amount"] = abs(_yr_money(amount))
           transaction["_yr_type"] = _yr_transaction_type(
               transaction
           )

           direction = _yr_savings_transfer_direction(
               transaction
           )

           transaction["_yr_transfer_direction"] = direction
           transaction["_yr_is_savings_transfer"] = (
               direction is not None
           )

           result.append(transaction)

       return result


# ============================================================
# 4. READ SAVINGS BALANCE
# ============================================================

def _yr_get_savings_balance(user_id=YEARLY_RATE_USER_ID):
       """
       Read the current savings balance.

       Important:
       This assumes each savings document's current_balance,
       balance, or amount field represents its CURRENT balance.
       If amount represents each historical deposit, adapt this
       function to your actual savings schema.
       """
       user_ids = _yr_user_ids(user_id)

       cursor = mongo.db.savings.find({
           "user_id": {"$in": user_ids}
       })

       total = 0.00

       for document in cursor:
           if not _yr_is_active_document(document):
               continue

           if document.get("current_balance") is not None:
               balance = document.get("current_balance")

           elif document.get("balance") is not None:
               balance = document.get("balance")

           else:
               balance = document.get("amount", 0)

           total += _yr_money(balance)

       return _yr_money(total)


# ============================================================
# 5. CALCULATE TRANSACTIONS FOR A YEAR
# ============================================================

def _yr_calculate_period(transactions, start, end):
       """
       Calculate transactions in [start, end).

       Opening balances are not income.
       Savings transfers are not income or expenses.
       """
       start = _yr_as_date(start)
       end = _yr_as_date(end)

       if start is None or end is None or end <= start:
           raise ValueError("Invalid financial-year period.")

       totals = {
           "total_gained": 0.00,
           "total_send": 0.00,

           "personal_exp": 0.00,
           "total_free": 0.00,
           "total_transport": 0.00,
           "personal_use": 0.00,
           "total_mb": 0.00,
           "total_currence": 0.00,

           "total_savings_transfers": 0.00,
           "transfers_to_savings": 0.00,
           "transfers_from_savings": 0.00,
           "transfers_unknown_direction": 0.00,

           "unclassified_transactions": 0.00,
           "unclassified_transaction_count": 0,
       }

       expense_fields = {
           "personal_exp",
           "total_free",
           "total_transport",
           "personal_use",
           "total_mb",
           "total_currence",
       }

       for transaction in transactions:
           tx_date = transaction.get("_yr_date")

           if tx_date is None:
               continue

           if not (start <= tx_date < end):
               continue

           amount = abs(
               _yr_money(transaction.get("_yr_amount"))
           )

           direction = transaction.get(
               "_yr_transfer_direction"
           )

           if direction:
               totals["total_savings_transfers"] += amount

               if direction == "to_savings":
                   totals["transfers_to_savings"] += amount

               elif direction == "from_savings":
                   totals["transfers_from_savings"] += amount

               else:
                   totals["transfers_unknown_direction"] += amount

               continue

           tx_type = (
               transaction.get("_yr_type")
               or _yr_transaction_type(transaction)
           )

           if tx_type == "income":
               totals["total_gained"] += amount

           elif tx_type == "expense":
               totals["total_send"] += amount

               bucket = _yr_expense_bucket(transaction)

               if bucket in expense_fields:
                   totals[bucket] += amount

           else:
               totals["unclassified_transactions"] += amount
               totals["unclassified_transaction_count"] += 1

       for key, value in list(totals.items()):
           if key != "unclassified_transaction_count":
               totals[key] = _yr_money(value)

       totals["total_rest"] = _yr_money(
           totals["total_gained"] - totals["total_send"]
       )

       return totals


# ============================================================
# 6. NORMALIZE SAVED TOTALS
# ============================================================

def _yr_normalize_totals(source):
       source = source or {}

       fields = (
           "total_gained",
           "total_send",
           "personal_exp",
           "total_free",
           "total_transport",
           "personal_use",
           "total_mb",
           "total_currence",
           "total_rest",
       )

       result = {
           key: _yr_money(source.get(key))
           for key in fields
       }

       if source.get("total_rest") is None:
           result["total_rest"] = _yr_money(
               result["total_gained"] - result["total_send"]
           )

       optional_fields = (
           "cash_rest",
           "saving_balance",
           "total_balance",
           "total_savings_transfers",
       )

       for key in optional_fields:
           if source.get(key) is not None:
               result[key] = _yr_money(source.get(key))

       return result


# ============================================================
# 6B. LIVE DEBT SUMMARY — CURRENT USER ONLY
# ============================================================

def _yr_debt_amount(value):
    """Safely read standard MongoDB numeric values and Decimal128."""
    try:
        if isinstance(value, Decimal128):
            value = value.to_decimal()
        return _yr_money(value)
    except Exception:
        return 0.00


def _yr_get_debt_summary(user_id, start=None, end=None, today=None):
    """Return live payable/receivable balances and period debt payments.

    Debt totals are reported separately from transaction income/expenses so
    the same debt or repayment is not accidentally double-counted.
    """
    user_ids = _yr_user_ids(user_id)
    today = _yr_as_date(today) if today else datetime.now(YEARLY_RATE_TZ).date()
    start_date = _yr_as_date(start) if start else None
    end_date = _yr_as_date(end) if end else None
    summary = {
        "debt_payable_principal": 0.0, "debt_payable_paid": 0.0,
        "debt_payable_remaining": 0.0, "debt_receivable_principal": 0.0,
        "debt_receivable_received": 0.0, "debt_receivable_remaining": 0.0,
        "debt_total_outstanding": 0.0, "debt_overdue_payable_remaining": 0.0,
        "debt_payable_count": 0, "debt_receivable_count": 0,
        "debt_unpaid_count": 0, "debt_partial_count": 0, "debt_overdue_count": 0,
        "debt_new_payable_this_year": 0.0, "debt_new_receivable_this_year": 0.0,
        "debt_payable_paid_this_year": 0.0, "debt_receivable_received_this_year": 0.0,
    }
    excluded = {"void", "deleted", "cancelled", "canceled", "archived", "inactive"}
    debt_by_id = {}
    try:
        for doc in mongo.db.debts.find({"user_id": {"$in": user_ids}}):
            status = str(doc.get("status") or "unpaid").strip().lower()
            if status in excluded or doc.get("status") is False:
                continue
            kind = str(doc.get("debt_type") or "").strip().lower()
            if kind not in {"payable", "receivable"}:
                continue
            principal = _yr_debt_amount(doc.get("principal_amount"))
            paid = min(principal, _yr_debt_amount(doc.get("paid_amount")))
            remaining = max(0.0, principal - paid)
            if status == "paid":
                remaining = 0.0
            debt_by_id[str(doc.get("_id", ""))] = kind
            if kind == "payable":
                summary["debt_payable_principal"] += principal
                summary["debt_payable_paid"] += paid
                summary["debt_payable_remaining"] += remaining
                summary["debt_payable_count"] += 1
            else:
                summary["debt_receivable_principal"] += principal
                summary["debt_receivable_received"] += paid
                summary["debt_receivable_remaining"] += remaining
                summary["debt_receivable_count"] += 1
            if status == "unpaid":
                summary["debt_unpaid_count"] += 1
            elif status == "partial":
                summary["debt_partial_count"] += 1
            due = _yr_as_date(doc.get("due_date"))
            if kind == "payable" and remaining > 0 and due and due < today:
                summary["debt_overdue_payable_remaining"] += remaining
                summary["debt_overdue_count"] += 1
            debt_date = _yr_as_date(doc.get("debt_date") or doc.get("created_at"))
            if start_date and end_date and debt_date and start_date <= debt_date < end_date:
                key = "debt_new_payable_this_year" if kind == "payable" else "debt_new_receivable_this_year"
                summary[key] += principal
    except Exception:
        # Optional collection/schema issues must not break the yearly report.
        pass

    # Payments are classified by their parent debt and exclude voided entries.
    if start_date and end_date:
        try:
            for payment in mongo.db.debt_payments.find({
                "user_id": {"$in": user_ids}, "voided": {"$ne": True}
            }):
                payment_date = _yr_as_date(payment.get("payment_date") or payment.get("created_at"))
                if not payment_date or not (start_date <= payment_date < end_date):
                    continue
                parent_id = str(payment.get("debt_id", ""))
                kind = debt_by_id.get(parent_id)
                if not kind and ObjectId.is_valid(parent_id):
                    parent = mongo.db.debts.find_one({
                        "_id": ObjectId(parent_id), "user_id": {"$in": user_ids}
                    })
                    if parent and str(parent.get("status") or "").lower() not in excluded:
                        kind = str(parent.get("debt_type") or "").lower()
                amount = _yr_debt_amount(payment.get("amount"))
                if kind == "payable":
                    summary["debt_payable_paid_this_year"] += amount
                elif kind == "receivable":
                    summary["debt_receivable_received_this_year"] += amount
        except Exception:
            pass

    summary["debt_total_outstanding"] = summary["debt_payable_remaining"] + summary["debt_receivable_remaining"]
    for key, value in list(summary.items()):
        summary[key] = int(value) if key.endswith("_count") else _yr_money(value)
    return summary


# ============================================================
# 7. FIND A YEAR RECORD
# ============================================================

def _yr_find_record(user_ids, label):
    """Find a yearly report only among the signed-in user's identifiers."""
    if not user_ids:
        raise ValueError("User identifiers are required.")
    return mongo.db.yearly_rates.find_one({
        "user_id": {"$in": user_ids},
        "year_label": label,
    })


# ============================================================
# 8. GET PREVIOUS CASH BALANCE
# ============================================================

def _yr_previous_cash_balance(record):
       """
       Carry forward previous cash, not the combined savings+cash.

       Known 2025 ~ 2026 breakdown:
           cash_rest      = $6
           saving_balance = $300
           total_rest     = $306
       """
       if not record:
           return 0.00

       if record.get("cash_rest") is not None:
           return _yr_money(record.get("cash_rest"))

       if (
           record.get("year_label") == "2025 ~ 2026"
           and str(record.get("user_id", "")) == YEARLY_RATE_USER_ID
       ):
           return 6.00

       # Legacy fallback for records without a saved split.
       return _yr_money(record.get("total_rest"))


# ============================================================
# 9. CALCULATE FINAL YEAR BALANCES
# ============================================================

def _yr_calculate_year_balances(
       totals,
       opening_cash,
       savings_balance,
):
       """
       Income = current financial-year income only.
       Cash = opening cash + income - expenses - deposits + withdrawals.
       Total = cash + current savings balance.
       """
       income = _yr_money(totals.get("total_gained"))
       expenses = _yr_money(totals.get("total_send"))

       opening_cash = _yr_money(opening_cash)
       saving_balance = _yr_money(savings_balance)

       to_savings = _yr_money(
           totals.get("transfers_to_savings")
       )

       from_savings = _yr_money(
           totals.get("transfers_from_savings")
       )

       cash_rest = _yr_money(
           opening_cash
           + income
           - expenses
           - to_savings
           + from_savings
       )

       total_balance = _yr_money(
           cash_rest + saving_balance
       )

       totals.update({
           "opening_balance": opening_cash,

           "period_income": income,
           "period_expenses": expenses,

           "total_gained": income,
           "total_send": expenses,

           "cash_rest": cash_rest,
           "saving_balance": saving_balance,

           "total_balance": total_balance,
           "total_rest": total_balance,

           "transfers_to_savings": to_savings,
           "transfers_from_savings": from_savings,
       })

       return totals


# ============================================================
# 10. MAIN YEARLY RATE SYNC
# ============================================================

def sync_yearly_rates_for_user(
       user_id=YEARLY_RATE_USER_ID,
):
       """
       Refresh yearly records for the configured user only.

       Current-year totals are recalculated from this user's transactions.
       The imported target account uses October 10 boundaries. Other accounts
       use their own registration anniversary as the full-year boundary.
       Previous cash and savings are carried forward separately.
       Existing closed-year figures are preserved.
       """
       user_ids = _yr_user_ids(user_id)
       requested_user_id = str(user_id or YEARLY_RATE_USER_ID).strip()
       user_oid = (
           ObjectId(requested_user_id)
           if ObjectId.is_valid(requested_user_id)
           else requested_user_id
       )
       is_target_user = _yr_is_target_user(requested_user_id)

       today = datetime.now(YEARLY_RATE_TZ).date()
       current_start = _yr_financial_start_for_user(today, requested_user_id)

       transactions = _yr_get_transactions(user_id)
       savings_balance = _yr_get_savings_balance(user_id)


       live_debt_summary = _yr_get_debt_summary(
           user_id=user_id,
           start=current_start,
           end=today + timedelta(days=1),
           today=today,
       )
       # The configured account retains imported history from 2021.
       # Every other account begins on its registration date and uses that
       # anniversary for each complete financial year. Earliest transactions
       # are a fallback only if the registration date cannot be found.
       created_date = _yr_get_user_created_date(requested_user_id)
       if is_target_user:
           first_start = YEARLY_RATE_START
       elif created_date:
           first_start = created_date
       else:
           first_start = current_start
           for transaction in transactions:
               tx_date = transaction.get("_yr_date")
               if tx_date is None:
                   continue
               tx_start = _yr_financial_start_for_user(tx_date, requested_user_id)
               if tx_start and tx_start < first_start:
                   first_start = tx_start

       created = 0
       updated = 0
       unchanged = 0

       start = first_start

       while start <= current_start:
           end = _yr_next_year_for_user(start, requested_user_id)
           label = _yr_year_label_for_user(start, requested_user_id)

           title = (
               f"Xisab Wadaredka Guud Sanadka {label}"
           )

           existing = _yr_find_record(user_ids, label)

           is_current = start == current_start
           is_closed = end <= today

           # ----------------------------------------------------
           # PRESERVE CLOSED-YEAR TOTALS
           # ----------------------------------------------------
           if existing is not None and not is_current:
               updates = {}

               if existing.get("status") != "closed":
                   updates["status"] = "closed"

               if existing.get("title") != title:
                   updates["title"] = title

               if (
                   _yr_as_date(existing.get("start_date"))
                   != start
               ):
                   updates["start_date"] = (
                       _yr_date_datetime(start)
                   )
                   updates["start_day"] = start.strftime("%a")

               if (
                   _yr_as_date(existing.get("end_date"))
                   != end
               ):
                   updates["end_date"] = (
                       _yr_date_datetime(end)
                   )
                   updates["end_day"] = end.strftime("%a")

               # Repair only the confirmed historical split.
               historical = (
                   YEARLY_RATE_HISTORY.get(label, {})
                   if is_target_user
                   else {}
               )

               for field in (
                   "cash_rest",
                   "saving_balance",
                   "total_balance",
               ):
                   if field not in historical:
                       continue

                   expected = _yr_money(historical[field])

                   if existing.get(field) is None or (
                       _yr_money(existing.get(field)) != expected
                   ):
                       updates[field] = expected

               if updates:
                   updates["updated_at"] = _yr_now()

                   mongo.db.yearly_rates.update_one(
                       {
                           "_id": existing["_id"],
                           "user_id": {"$in": user_ids},
                       },
                       {"$set": updates},
                   )

                   updated += 1

               else:
                   unchanged += 1

               start = end
               continue

           # ----------------------------------------------------
           # GET CURRENT PERIOD TRANSACTION TOTALS
           # ----------------------------------------------------
           # Current year must ALWAYS be calculated from transactions.
           # Do not use a historical snapshot as current income.
           if is_current:
               totals = _yr_calculate_period(
                   transactions,
                   start,
                   today + timedelta(days=1),
               )

           elif existing is None:
               historical = (
                   YEARLY_RATE_HISTORY.get(label)
                   if is_target_user
                   else None
               )

               if historical is not None:
                   totals = _yr_normalize_totals(historical)

               else:
                   totals = _yr_calculate_period(
                       transactions,
                       start,
                       end,
                   )

           else:
               totals = _yr_calculate_period(
                   transactions,
                   start,
                   end,
               )

           # ----------------------------------------------------
           # FIND PREVIOUS YEAR'S CASH
           # ----------------------------------------------------
           previous_label = f"{start.year - 1} ~ {start.year}"

           previous = (
               _yr_find_record(user_ids, previous_label)
               if start > first_start
               else None
           )

           opening_cash = _yr_previous_cash_balance(previous)

           # ----------------------------------------------------
           # CURRENT YEAR: CASH + SAVINGS
           # ----------------------------------------------------
           if is_current:
               # The live savings collection is the source of truth for the
               # CURRENT savings balance. A withdrawal used to pay a debt may
               # update savings.current_balance without being recorded as a
               # normal savings-transfer transaction. Rebuilding from last
               # year's $300 alone would therefore incorrectly keep $300 and
               # overstate this year's Recorded Balance by $10.
               #
               # Keep last year's closing savings as the opening/reference
               # amount, but use the live current_balance (e.g. $290) for the
               # current-year closing balance. Do not apply transfers a second
               # time because the live balance already includes them.
               if previous and previous.get("saving_balance") is not None:
                   opening_savings = _yr_money(
                       previous.get("saving_balance")
                   )
               else:
                   savings_to_add = _yr_money(
                       totals.get("transfers_to_savings")
                   )
                   savings_to_remove = _yr_money(
                       totals.get("transfers_from_savings")
                   )
                   opening_savings = _yr_money(
                       _yr_money(savings_balance)
                       - savings_to_add
                       + savings_to_remove
                   )

               calculated_savings_balance = _yr_money(savings_balance)
               totals["opening_savings_balance"] = opening_savings

               totals = _yr_calculate_year_balances(
                   totals=totals,
                   opening_cash=opening_cash,
                   savings_balance=calculated_savings_balance,
               )
               totals["opening_savings_balance"] = opening_savings

           # Calculate a missing non-historical year.
           elif existing is None and (
               not is_target_user or label not in YEARLY_RATE_HISTORY
           ):
               totals = _yr_calculate_year_balances(
                   totals=totals,
                   opening_cash=opening_cash,
                   savings_balance=savings_balance,
               )

           # ----------------------------------------------------
           # Current-year debt balances are a separate live snapshot.
           # They are not mixed into transaction income/expense totals.
           if is_current:
               totals.update(live_debt_summary)
               # Approximate liquid position after known debts. This is kept
               # separate from cash_rest/total_balance to avoid rewriting the
               # existing cash-and-savings accounting formula.
               totals["financial_position_after_debt"] = _yr_money(
                   _yr_money(totals.get("total_balance"))
                   - _yr_money(live_debt_summary.get("debt_payable_remaining"))
                   + _yr_money(live_debt_summary.get("debt_receivable_remaining"))
               )

           # BUILD DOCUMENT
           # ----------------------------------------------------
           document = {
               "user_id": user_oid,

               "title": title,
               "year_label": label,

               "start_day": start.strftime("%a"),
               "start_date": _yr_date_datetime(start),

               "end_day": end.strftime("%a"),
               "end_date": _yr_date_datetime(end),

               **totals,

               "space_between": (
                   "1 Year, 0 Months and 0 Days"
               ),

               "status": "closed" if is_closed else "active",
               "updated_at": _yr_now(),
           }

           if existing is not None:
               mongo.db.yearly_rates.update_one(
                   {
                       "_id": existing["_id"],
                       "user_id": {"$in": user_ids},
                   },
                   {"$set": document},
               )

               updated += 1

           else:
               document["created_at"] = _yr_now()

               mongo.db.yearly_rates.insert_one(document)

               created += 1

           start = end

       # --------------------------------------------------------
       # RETURN THE CURRENT YEAR'S RESULTS
       # --------------------------------------------------------
       current_label = _yr_year_label_for_user(current_start, requested_user_id)

       current_record = (
           _yr_find_record(user_ids, current_label) or {}
       )

       previous_label = (
           f"{current_start.year - 1} ~ {current_start.year}"
       )

       previous_record = _yr_find_record(
           user_ids,
           previous_label,
       )

       return {
           "user_id": requested_user_id,

           "created": created,
           "updated": updated,
           "unchanged": unchanged,

           "current_year": current_label,
           "previous_year": previous_label,

           "opening_balance": _yr_money(
               current_record.get("opening_balance")
           ),

           "period_income": _yr_money(
               current_record.get("period_income")
           ),

           "period_expenses": _yr_money(
               current_record.get("period_expenses")
           ),

           "cash_rest": _yr_money(
               current_record.get("cash_rest")
           ),

           "saving_balance": _yr_money(
               current_record.get("saving_balance")
           ),

           "opening_savings_balance": _yr_money(
               current_record.get("opening_savings_balance")
           ),

           "total_rest": _yr_money(
               current_record.get("total_rest")
           ),

           "total_balance": _yr_money(
               current_record.get("total_balance")
           ),

           "live_savings_balance": savings_balance,
            "debt_summary": live_debt_summary,

           "transfers_to_savings": _yr_money(
               current_record.get("transfers_to_savings")
           ),

           "transfers_from_savings": _yr_money(
               current_record.get("transfers_from_savings")
           ),

           "transfers_unknown_direction": _yr_money(
               current_record.get(
                   "transfers_unknown_direction"
               )
           ),

           "unclassified_transactions": _yr_money(
               current_record.get(
                   "unclassified_transactions"
               )
           ),

           "previous_year_total": (
               _yr_money(previous_record.get("total_rest"))
               if previous_record
               else 0.00
           ),

           "previous_year_cash": (
               _yr_previous_cash_balance(previous_record)
           ),

           "today": today.isoformat(),
       }


# ============================================================
# 11. BACKWARD-COMPATIBLE FUNCTION
# ============================================================

def sync_yearly_rates_for_all_users(user_id=None):
    """Backward-compatible wrapper; syncs one specified user only."""
    requested_user_id = str(user_id or YEARLY_RATE_USER_ID)
    result = sync_yearly_rates_for_user(requested_user_id)
    return {
        "users_found": 1,
        "users_synced": 1,
        "failures": [],
        "results": [result],
    }


# ============================================================
# 12. OPTIONAL DELETE FUNCTION
# ============================================================

def clear_yearly_rates_for_target_user():
       """
       Delete yearly summary documents for this user only.
       Never call this automatically during a page refresh.
       """
       user_ids = _yr_user_ids(YEARLY_RATE_USER_ID)

       result = mongo.db.yearly_rates.delete_many({
           "user_id": {"$in": user_ids}
       })

       return {
           "user_id": YEARLY_RATE_USER_ID,
           "deleted_yearly_records": int(
               result.deleted_count
           ),
       }


# ============================================================
# 13. READ-ONLY TRANSACTION DIAGNOSTICS
# ============================================================

def diagnose_yearly_rate_transactions(
       user_id=YEARLY_RATE_USER_ID,
       start=None,
       end=None,
):
       """
       Inspect transactions without modifying the database.
       """
       _yr_user_ids(user_id)

       transactions = _yr_get_transactions(user_id)

       start_date = _yr_as_date(start) if start else None
       end_date = _yr_as_date(end) if end else None

       report = {
           "user_id": str(user_id or YEARLY_RATE_USER_ID),
           "transactions_checked": 0,

           "income_count": 0,
           "income_total": 0.00,

           "expense_count": 0,
           "expense_total": 0.00,

           "savings_to_count": 0,
           "savings_to_total": 0.00,

           "savings_from_count": 0,
           "savings_from_total": 0.00,

           "unknown_transfer_count": 0,
           "unknown_transfer_total": 0.00,

           "unclassified_count": 0,
           "unclassified_total": 0.00,

           "samples": [],
       }

       for transaction in transactions:
           tx_date = transaction.get("_yr_date")

           if start_date and (
               tx_date is None or tx_date < start_date
           ):
               continue

           if end_date and (
               tx_date is None or tx_date >= end_date
           ):
               continue

           report["transactions_checked"] += 1

           amount = _yr_money(
               transaction.get("_yr_amount")
           )

           direction = transaction.get(
               "_yr_transfer_direction"
           )

           tx_type = transaction.get("_yr_type")

           if direction == "to_savings":
               report["savings_to_count"] += 1
               report["savings_to_total"] += amount

           elif direction == "from_savings":
               report["savings_from_count"] += 1
               report["savings_from_total"] += amount

           elif direction == "transfer":
               report["unknown_transfer_count"] += 1
               report["unknown_transfer_total"] += amount

           elif tx_type == "income":
               report["income_count"] += 1
               report["income_total"] += amount

           elif tx_type == "expense":
               report["expense_count"] += 1
               report["expense_total"] += amount

           else:
               report["unclassified_count"] += 1
               report["unclassified_total"] += amount

           if len(report["samples"]) < 100:
               report["samples"].append({
                   "date": (
                       tx_date.isoformat()
                       if tx_date
                       else None
                   ),
                   "amount": amount,
                   "type": tx_type,
                   "transfer_direction": direction,
                   "category": transaction.get("category"),
                   "item": transaction.get("item"),
                   "description": transaction.get("description"),
                   "note": transaction.get("note"),
                   "title": transaction.get("title"),
               })

       money_fields = (
           "income_total",
           "expense_total",
           "savings_to_total",
           "savings_from_total",
           "unknown_transfer_total",
           "unclassified_total",
       )

       for field in money_fields:
           report[field] = _yr_money(report[field])

       report["savings_balance"] = (
           _yr_get_savings_balance(user_id)
       )

       return report



# ------------------------------------------------------------
# 4. YEARLY RATE PAGE
# Each signed-in user sees their own report only
# Financial year: October 10 -> October 10
# Timezone: Africa/Mogadishu
# ------------------------------------------------------------

@bp.route("/yearly-rate")
@bp.route("/yearly-rate/<rate_id>")
@login_required
def yearly_rate(rate_id=None):
    from datetime import datetime, date, timezone
    from bson import ObjectId
    from flask import abort, render_template
    from werkzeug.exceptions import HTTPException

    TARGET_USER_ID = YEARLY_RATE_USER_ID

    try:
        # --------------------------------------------------
        # 1. AUTHORIZE THE SIGNED-IN USER'S OWN REPORT
        # --------------------------------------------------
        user_id = str(current_user.get_id() if hasattr(current_user, "get_id") else current_user.id)
        user_ids = _yr_user_ids(user_id)

        # --------------------------------------------------
        # 2. GET CURRENT FINANCIAL YEAR
        # --------------------------------------------------
        today = datetime.now(YEARLY_RATE_TZ).date()

        current_start = _yr_financial_start_for_user(today, user_id)
        current_end = _yr_next_year_for_user(current_start, user_id)
        current_label = _yr_year_label_for_user(current_start, user_id)

        # --------------------------------------------------
        # 3. SYNC THIS USER'S YEARLY RECORDS
        # --------------------------------------------------
        # Updates/creates only the signed-in user's yearly records.
        # Does not delete transactions or savings.
        sync_result = sync_yearly_rates_for_user(
            user_id=user_id
        )

        # --------------------------------------------------
        # 4. READ-ONLY DIAGNOSTICS FOR CURRENT FINANCIAL YEAR
        # --------------------------------------------------
        # Diagnostic function only reads transactions/savings.
        # It does not change database records.
        diagnostic_result = diagnose_yearly_rate_transactions(
            user_id=user_id,
            start=current_start,
            end=current_end,
        )
        debt_summary = _yr_get_debt_summary(
            user_id=user_id,
            start=current_start,
            end=today + timedelta(days=1),
            today=today,
        )

        # --------------------------------------------------
        # 5. DATE FORMATTING HELPERS
        # --------------------------------------------------
        def local_midnight_utc(local_date):
            return _yr_date_datetime(local_date)

        def format_local_date(value):
            if isinstance(value, datetime):
                if value.tzinfo is None:
                    value = value.replace(tzinfo=timezone.utc)

                return value.astimezone(
                    YEARLY_RATE_TZ
                ).strftime("%d %b %Y")

            if isinstance(value, date):
                return value.strftime("%d %b %Y")

            return ""

        # --------------------------------------------------
        # 6. REPAIR DATE METADATA ONLY
        # --------------------------------------------------
        # This section does not recalculate financial totals.
        # It only repairs date/title/label/status metadata.
        #
        # Important: updated_at is changed ONLY if metadata
        # actually needs repair, preventing writes on every GET.

        cursor = mongo.db.yearly_rates.find({
            "user_id": {"$in": user_ids}
        })

        for doc in cursor:
            label = str(doc.get("year_label", "")).strip()

            start_year = None

            try:
                normalized_label = (
                    label.replace("–", "~")
                    .replace("—", "~")
                    .replace("-", "~")
                )

                parts = normalized_label.split("~")

                if len(parts) == 2:
                    start_year = int(parts[0].strip())

            except (ValueError, IndexError):
                start_year = None

            # Fall back to start_date if the label is invalid.
            if start_year is None:
                existing_start = doc.get("start_date")

                if isinstance(existing_start, datetime):
                    if existing_start.tzinfo is None:
                        existing_start = existing_start.replace(
                            tzinfo=timezone.utc
                        )

                    start_year = existing_start.astimezone(
                        YEARLY_RATE_TZ
                    ).year

                elif isinstance(existing_start, date):
                    start_year = existing_start.year

            if start_year is None:
                continue

            correct_start = _yr_user_year_start(start_year, user_id)
            correct_end = _yr_user_year_start(start_year + 1, user_id)

            correct_label = (
                f"{correct_start.year} ~ {correct_end.year}"
            )

            updates = {
                "start_date": local_midnight_utc(correct_start),
                "end_date": local_midnight_utc(correct_end),
                "start_day": correct_start.strftime("%a"),
                "end_day": correct_end.strftime("%a"),
                "year_label": correct_label,
                "title": (
                    "Xisab Wadaredka Guud Sanadka "
                    f"{correct_label}"
                ),
                "space_between": "1 Year, 0 Months and 0 Days",
            }

            # Repair status without touching financial totals.
            if correct_start == current_start:
                if doc.get("status") != "active":
                    updates["status"] = "active"

            elif correct_end <= today:
                if doc.get("status") != "closed":
                    updates["status"] = "closed"

            # Compare metadata before writing.
            changed_fields = {}

            for key, new_value in updates.items():
                old_value = doc.get(key)

                if key in ("start_date", "end_date"):
                    if isinstance(old_value, datetime):
                        if old_value.tzinfo is None:
                            old_value = old_value.replace(
                                tzinfo=timezone.utc
                            )

                        if old_value.astimezone(
                            timezone.utc
                        ) != new_value:
                            changed_fields[key] = new_value
                    else:
                        changed_fields[key] = new_value

                elif old_value != new_value:
                    changed_fields[key] = new_value

            if changed_fields:
                changed_fields["updated_at"] = datetime.now(
                    timezone.utc
                )

                mongo.db.yearly_rates.update_one(
                    {
                        "_id": doc["_id"],
                        "user_id": {"$in": user_ids},
                    },
                    {
                        "$set": changed_fields
                    },
                )

        # --------------------------------------------------
        # 7. LOAD REQUESTED YEARLY RATE RECORD
        # --------------------------------------------------
        if rate_id:
            if not ObjectId.is_valid(rate_id):
                abort(
                    404,
                    description="Invalid Yearly Rate ID",
                )

            rate_doc = mongo.db.yearly_rates.find_one({
                "_id": ObjectId(rate_id),
                "user_id": {"$in": user_ids},
            })

            if not rate_doc:
                abort(
                    404,
                    description="Yearly Rate not found",
                )

        else:
            rate_doc = mongo.db.yearly_rates.find_one({
                "user_id": {"$in": user_ids},
                "year_label": current_label,
            })

            if not rate_doc:
                abort(
                    404,
                    description=(
                        "Current financial year was not created."
                    ),
                )

        # --------------------------------------------------
        # 8. LOAD ALL YEARLY RATE RECORDS
        # --------------------------------------------------
        all_rates_cursor = mongo.db.yearly_rates.find({
            "user_id": {"$in": user_ids}
        }).sort("start_date", -1)

        all_rates = [
            YearlyRate(doc)
            for doc in all_rates_cursor
        ]

        # Keep raw MongoDB documents for templates that use
        # yearly_rates directly.
        yearly_rates = list(
            mongo.db.yearly_rates.find({
                "user_id": {"$in": user_ids}
            }).sort("start_date", -1)
        )

        # --------------------------------------------------
        # 9. RENDER TEMPLATE
        # --------------------------------------------------
        rate = YearlyRate(rate_doc)

        return render_template(
            "backend/pages/components/yearly_rates/yearly_rate.html",
            rate=rate,
            all_rates=all_rates,
            yearly_rates=yearly_rates,
            start_date_display=format_local_date(
                rate_doc.get("start_date")
            ),
            end_date_display=format_local_date(
                rate_doc.get("end_date")
            ),
            sync_result=sync_result,
            diagnostic_result=diagnostic_result,
            debt_summary=debt_summary,
        )

    except HTTPException:
        raise

    except Exception:
        import traceback
        traceback.print_exc()
        raise



@bp.route("/saving-topup", methods=["POST"])
@login_required
def saving_topup():

    from bson import ObjectId
    from datetime import datetime
    from flask import request, jsonify
    import math
    import secrets

    # ============================================================
    # RESPONSE HELPERS
    # ============================================================

    def error_response(message, status=400):
        return jsonify({
            "success": False,
            "error": message,
            "message": message
        }), status

    # ============================================================
    # GET JSON DATA
    # ============================================================

    data = request.get_json(silent=True)

    if not data:
        return error_response(
            "No data provided.",
            400
        )

    saving_id = data.get("saving_id")
    account_id = data.get("account_id")
    amount = data.get("amount")

    # ============================================================
    # REQUIRED FIELDS
    # ============================================================

    if not saving_id:
        return error_response(
            "Saving account is required.",
            400
        )

    if not account_id:
        return error_response(
            "Source account is required.",
            400
        )

    if amount is None or amount == "":
        return error_response(
            "Amount is required.",
            400
        )

    # ============================================================
    # VALIDATE AMOUNT
    # ============================================================

    try:
        amount = float(amount)

    except (TypeError, ValueError):
        return error_response(
            "Invalid amount.",
            400
        )

    if not math.isfinite(amount):
        return error_response(
            "Invalid amount.",
            400
        )

    if amount <= 0:
        return error_response(
            "Amount must be greater than zero.",
            400
        )

    # ============================================================
    # OBJECT IDS
    # ============================================================

    try:

        saving_obj_id = ObjectId(
            str(saving_id)
        )

        account_obj_id = ObjectId(
            str(account_id)
        )

    except Exception:

        return error_response(
            "Invalid account or saving ID.",
            400
        )

    # ============================================================
    # CURRENT USER
    # ============================================================

    user_id = str(
        current_user.id
    )

    try:

        user_object_id = ObjectId(
            user_id
        )

    except Exception:

        user_object_id = None

    # ============================================================
    # USER FILTER
    # Supports STRING + ObjectId
    # ============================================================

    if current_user.role == UserRole.superadmin.value:

        user_filter = {}

    else:

        owner_conditions = [
            {
                "user_id": user_id
            }
        ]

        if user_object_id:

            owner_conditions.append({
                "user_id": user_object_id
            })

        user_filter = {
            "$or": owner_conditions
        }

    # ============================================================
    # GET SAVING
    # ============================================================

    saving_query = {
        "_id": saving_obj_id
    }

    saving_query.update(
        user_filter
    )

    saving = mongo.db.savings.find_one(
        saving_query
    )

    if not saving:

        return error_response(
            "Saving not found.",
            404
        )

    # ============================================================
    # GET SOURCE ACCOUNT
    # ============================================================

    account_query = {
        "_id": account_obj_id
    }

    account_query.update(
        user_filter
    )

    account = mongo.db.accounts.find_one(
        account_query
    )

    if not account:

        return error_response(
            "Source account not found.",
            404
        )

    # ============================================================
    # ACCOUNT BALANCE BEFORE
    # ============================================================

    try:

        account_balance_before = float(
            account.get("balance", 0) or 0
        )

    except (TypeError, ValueError):

        account_balance_before = 0.0

    # ============================================================
    # SAVING BALANCE BEFORE
    # ============================================================

    try:

        saving_balance_before = float(
            saving.get("current_balance", 0) or 0
        )

    except (TypeError, ValueError):

        saving_balance_before = 0.0

    # ============================================================
    # CURRENCY
    # ============================================================

    account_currency = (
        account.get("currency")
        or "USD"
    )

    saving_currency = (
        saving.get("currency")
        or account_currency
        or "USD"
    )

    # ============================================================
    # CURRENCY CHECK
    # ============================================================

    if (
        account_currency
        and saving_currency
        and account_currency != saving_currency
    ):

        return error_response(
            (
                "Currency mismatch. "
                f"Account uses {account_currency}, "
                f"Saving uses {saving_currency}."
            ),
            400
        )

    currency = (
        account_currency
        or saving_currency
        or "USD"
    )

    # ============================================================
    # CHECK ACCOUNT BALANCE
    # ============================================================

    if amount > account_balance_before:

        return error_response(
            (
                "Insufficient account balance. "
                f"Available "
                f"{currency} "
                f"{account_balance_before:,.2f}"
            ),
            400
        )

    # ============================================================
    # NAMES
    # ============================================================

    account_name = (
        account.get("name")
        or account.get("account_name")
        or "Unknown Account"
    )

    saving_name = (
        saving.get("name")
        or saving.get("saving_name")
        or saving.get("title")
        or "Unknown Saving"
    )

    # ============================================================
    # NEW BALANCES
    # ============================================================

    account_balance_after = (
        account_balance_before - amount
    )

    saving_balance_after = (
        saving_balance_before + amount
    )

    # ============================================================
    # REFERENCE
    # ============================================================

    reference_no = (
        "SAV-"
        + datetime.utcnow().strftime(
            "%Y%m%d%H%M%S"
        )
        + "-"
        + secrets.token_hex(3).upper()
    )

    # ============================================================
    # TIMESTAMP
    # ============================================================

    now = datetime.utcnow()

    # ============================================================
    # DEBUG BEFORE TRANSACTION
    # ============================================================

    print(
        "\n=================================================="
    )

    print(
        "SAVING TOPUP START"
    )

    print(
        "USER:",
        user_id
    )

    print(
        "REFERENCE:",
        reference_no
    )

    print(
        "FROM ACCOUNT:",
        account_name,
        str(account_obj_id)
    )

    print(
        "TO SAVING:",
        saving_name,
        str(saving_obj_id)
    )

    print(
        "AMOUNT:",
        amount,
        currency
    )

    print(
        "ACCOUNT BEFORE:",
        account_balance_before
    )

    print(
        "ACCOUNT AFTER:",
        account_balance_after
    )

    print(
        "SAVING BEFORE:",
        saving_balance_before
    )

    print(
        "SAVING AFTER:",
        saving_balance_after
    )

    print(
        "==================================================\n"
    )

    # ============================================================
    # STEP 1
    # ACCOUNT → REMOVE MONEY
    #
    # IMPORTANT:
    # Atomic balance check
    # ============================================================

    account_result = mongo.db.accounts.update_one(

        {
            "_id": account_obj_id,

            **user_filter,

            "balance": {
                "$gte": amount
            }
        },

        {
            "$inc": {
                "balance": -amount
            },

            "$set": {
                "updated_at": now
            }
        }

    )

    if account_result.modified_count != 1:

        return error_response(
            (
                "Failed to remove money from source "
                "account. The balance may have changed."
            ),
            400
        )

    # ============================================================
    # STEP 2
    # SAVING → ADD MONEY
    # ============================================================

    saving_result = mongo.db.savings.update_one(

        {
            "_id": saving_obj_id,

            **user_filter
        },

        {
            "$inc": {
                "current_balance": amount
            },

            "$set": {
                "updated_at": now
            }
        }

    )

    # ============================================================
    # ROLLBACK IF SAVING UPDATE FAILED
    # ============================================================

    if saving_result.modified_count != 1:

        mongo.db.accounts.update_one(

            {
                "_id": account_obj_id
            },

            {
                "$inc": {
                    "balance": amount
                },

                "$set": {
                    "updated_at": now
                }
            }

        )

        return error_response(
            (
                "Failed to add money to saving. "
                "Account balance has been restored."
            ),
            500
        )

    # ============================================================
    # STEP 3
    # CREATE MASTER TRANSFER RECORD
    # ============================================================

    try:

        transfer_document = {

            # ====================================================
            # IDENTIFICATION
            # ====================================================

            "user_id":
                user_id,

            "transfer_type":
                "account_to_saving",

            "direction":
                "deposit",

            # ====================================================
            # SOURCE ACCOUNT
            # ====================================================

            "from_account":
                account_obj_id,

            "from_account_name":
                account_name,

            "from_type":
                "Account",

            # ====================================================
            # DESTINATION SAVING
            # ====================================================

            "to_saving":
                saving_obj_id,

            "to_saving_name":
                saving_name,

            "to_type":
                "Saving",

            # ====================================================
            # AMOUNT
            # ====================================================

            "amount":
                amount,

            "currency":
                currency,

            # ====================================================
            # STATUS
            # ====================================================

            "status":
                "completed",

            # ====================================================
            # REFERENCE
            # ====================================================

            "reference":
                reference_no,

            "reference_no":
                reference_no,

            "transfer_no":
                reference_no,

            # ====================================================
            # DESCRIPTION
            # ====================================================

            "description":
                "Account to Saving deposit",

            "note":
                (
                    f"Deposit from "
                    f"{account_name} "
                    f"to "
                    f"{saving_name}"
                ),

            # ====================================================
            # ACCOUNT BALANCE AUDIT
            # ====================================================

            "account_balance_before":
                account_balance_before,

            "account_balance_after":
                account_balance_after,

            # ====================================================
            # SAVING BALANCE AUDIT
            # ====================================================

            "saving_balance_before":
                saving_balance_before,

            "saving_balance_after":
                saving_balance_after,

            # ====================================================
            # CREATED / UPDATED
            # ====================================================

            "created_at":
                now,

            "updated_at":
                now
        }

        # --------------------------------------------------------
        # INSERT MASTER
        # --------------------------------------------------------

        transfer_result = (
            mongo.db.account_transfers.insert_one(
                transfer_document
            )
        )

        transfer_id = (
            transfer_result.inserted_id
        )

    except Exception as transfer_error:

        print(
            "ACCOUNT TRANSFER INSERT ERROR:",
            repr(transfer_error)
        )

        # ========================================================
        # ROLLBACK SAVING
        # ========================================================

        mongo.db.savings.update_one(

            {
                "_id": saving_obj_id
            },

            {
                "$inc": {
                    "current_balance": -amount
                },

                "$set": {
                    "updated_at": now
                }
            }

        )

        # ========================================================
        # ROLLBACK ACCOUNT
        # ========================================================

        mongo.db.accounts.update_one(

            {
                "_id": account_obj_id
            },

            {
                "$inc": {
                    "balance": amount
                },

                "$set": {
                    "updated_at": now
                }
            }

        )

        return error_response(
            (
                "Transfer history could not be saved. "
                "The transaction was rolled back."
            ),
            500
        )

    # ============================================================
    # STEP 4
    # GENERAL TRANSACTION RECORD
    #
    # This allows the normal transactions report
    # to also understand the movement.
    # ============================================================

    try:

        transaction_document = {

            # ====================================================
            # USER
            # ====================================================

            "user_id":
                user_id,

            # ====================================================
            # ACCOUNT
            # ====================================================

            "account_id":
                account_obj_id,

            # ====================================================
            # TRANSACTION TYPE
            # ====================================================

            "transaction_type":
                "transfer_out",

            "type":
                "transfer_out",

            # ====================================================
            # AMOUNT
            # ====================================================

            "amount":
                amount,

            "currency":
                currency,

            # ====================================================
            # CATEGORY
            # ====================================================

            "category":
                "Saving Transfer",

            "item":
                f"Saving Deposit - {saving_name}",

            # ====================================================
            # DESCRIPTION
            # ====================================================

            "description":
                (
                    f"Transfer from "
                    f"{account_name} "
                    f"to "
                    f"{saving_name}"
                ),

            "note":
                (
                    f"Money moved from "
                    f"{account_name} "
                    f"to "
                    f"{saving_name}"
                ),

            # ====================================================
            # REFERENCE
            # ====================================================

            "reference_no":
                reference_no,

            "reference":
                reference_no,

            # ====================================================
            # TRANSFER ID
            # ====================================================

            "transfer_id":
                transfer_id,

            # ====================================================
            # ROUTE
            # ====================================================

            "from_account":
                account_obj_id,

            "from_account_name":
                account_name,

            "to_saving":
                saving_obj_id,

            "to_saving_name":
                saving_name,

            # ====================================================
            # BALANCE AUDIT
            # ====================================================

            "account_balance_before":
                account_balance_before,

            "account_balance_after":
                account_balance_after,

            "saving_balance_before":
                saving_balance_before,

            "saving_balance_after":
                saving_balance_after,

            # ====================================================
            # DATE
            # ====================================================

            "date":
                now,

            "created_at":
                now,

            "updated_at":
                now,

            "status":
                True
        }

        mongo.db.transactions.insert_one(
            transaction_document
        )

    except Exception as transaction_error:

        print(
            "GENERAL TRANSACTION INSERT ERROR:",
            repr(transaction_error)
        )

        # ========================================================
        # IMPORTANT
        #
        # Master transfer already exists.
        # Do NOT rollback balances here.
        #
        # The master account_transfers record is the
        # source of truth.
        # ========================================================

    # ============================================================
    # STEP 5
    # SAVING TRANSACTION HISTORY
    # ============================================================

    try:

        saving_transaction_document = {

            "user_id":
                user_id,

            "saving_id":
                saving_obj_id,

            "account_id":
                account_obj_id,

            "transaction_type":
                "deposit",

            "amount":
                amount,

            "currency":
                currency,

            "description":
                (
                    f"Deposit from "
                    f"{account_name}"
                ),

            "note":
                (
                    f"Saving deposit from "
                    f"{account_name}"
                ),

            "reference_no":
                reference_no,

            "reference":
                reference_no,

            "transfer_id":
                transfer_id,

            "from_account":
                account_obj_id,

            "from_account_name":
                account_name,

            "saving_balance_before":
                saving_balance_before,

            "saving_balance_after":
                saving_balance_after,

            "account_balance_before":
                account_balance_before,

            "account_balance_after":
                account_balance_after,

            "date":
                now,

            "created_at":
                now,

            "updated_at":
                now,

            "status":
                True
        }

        mongo.db.saving_transactions.insert_one(
            saving_transaction_document
        )

    except Exception as saving_history_error:

        print(
            "SAVING TRANSACTION HISTORY ERROR:",
            repr(saving_history_error)
        )

    # ============================================================
    # FINAL RESPONSE
    # ============================================================

    response_data = {

        "success":
            True,

        "message":
            (
                "Money moved from Account → Saving "
                "successfully."
            ),

        # ========================================================
        # MASTER TRANSFER
        # ========================================================

        "transfer_id":
            str(transfer_id),

        "transfer_type":
            "account_to_saving",

        "direction":
            "deposit",

        "status":
            "completed",

        # ========================================================
        # REFERENCE
        # ========================================================

        "reference":
            reference_no,

        "reference_no":
            reference_no,

        # ========================================================
        # SOURCE
        # ========================================================

        "from_account":
            account_name,

        "from_account_id":
            str(account_obj_id),

        "from_type":
            "Account",

        # ========================================================
        # DESTINATION
        # ========================================================

        "to_saving":
            saving_name,

        "to_saving_id":
            str(saving_obj_id),

        "to_type":
            "Saving",

        # ========================================================
        # MONEY
        # ========================================================

        "amount":
            amount,

        "currency":
            currency,

        # ========================================================
        # ACCOUNT AUDIT
        # ========================================================

        "account_balance_before":
            account_balance_before,

        "account_balance_after":
            account_balance_after,

        # ========================================================
        # SAVING AUDIT
        # ========================================================

        "saving_balance_before":
            saving_balance_before,

        "saving_balance_after":
            saving_balance_after,

        # ========================================================
        # DATE
        # ========================================================

        "created_at":
            now.isoformat()
    }

    # ============================================================
    # DEBUG FINAL REPORT
    # ============================================================

    print(
        "\n=================================================="
    )

    print(
        "SAVING TOPUP COMPLETED"
    )

    print(
        "Transfer ID:",
        str(transfer_id)
    )

    print(
        "Reference:",
        reference_no
    )

    print(
        "Account:",
        account_name
    )

    print(
        "Saving:",
        saving_name
    )

    print(
        "Amount:",
        f"{currency} {amount:,.2f}"
    )

    print(
        "Account:",
        f"{account_balance_before:,.2f}",
        "→",
        f"{account_balance_after:,.2f}"
    )

    print(
        "Saving:",
        f"{saving_balance_before:,.2f}",
        "→",
        f"{saving_balance_after:,.2f}"
    )

    print(
        "==================================================\n"
    )

    return jsonify(
        response_data
    ), 200



@bp.route("/saving-withdraw", methods=["POST"])
@login_required
def saving_withdraw():

    # ============================================================
    # GET JSON DATA
    # ============================================================

    data = request.get_json(silent=True)

    if not data:

        return jsonify({
            "success": False,
            "error": "No data provided"
        }), 400


    saving_id = data.get("saving_id")
    account_id = data.get("account_id")
    amount = data.get("amount")


    # ============================================================
    # REQUIRED FIELDS
    # ============================================================

    if not saving_id:

        return jsonify({
            "success": False,
            "error": "Saving account is required."
        }), 400


    if not account_id:

        return jsonify({
            "success": False,
            "error": "Destination account is required."
        }), 400


    if amount is None or amount == "":

        return jsonify({
            "success": False,
            "error": "Amount is required."
        }), 400


    # ============================================================
    # AMOUNT VALIDATION
    # ============================================================

    try:

        amount = float(amount)

    except (TypeError, ValueError):

        return jsonify({
            "success": False,
            "error": "Invalid amount."
        }), 400


    if amount <= 0:

        return jsonify({
            "success": False,
            "error": "Amount must be greater than zero."
        }), 400


    # ============================================================
    # PREVENT NaN / INFINITY
    # ============================================================

    import math

    if not math.isfinite(amount):

        return jsonify({
            "success": False,
            "error": "Invalid amount."
        }), 400


    # ============================================================
    # OBJECT ID VALIDATION
    # ============================================================

    try:

        saving_obj_id = ObjectId(
            str(saving_id)
        )

        account_obj_id = ObjectId(
            str(account_id)
        )

    except Exception:

        return jsonify({
            "success": False,
            "error": "Invalid saving or account ID."
        }), 400


    # ============================================================
    # CURRENT USER
    # ============================================================

    user_id = str(
        current_user.id
    )


    # ============================================================
    # USER FILTER
    # Supports STRING + ObjectId
    # ============================================================

    try:

        user_object_id = ObjectId(
            user_id
        )

        user_filter = {

            "$or": [

                {
                    "user_id": user_id
                },

                {
                    "user_id": user_object_id
                }

            ]

        }

    except Exception:

        user_filter = {

            "user_id": user_id

        }


    # ============================================================
    # GET SAVING
    # ============================================================

    saving = mongo.db.savings.find_one({

        "_id": saving_obj_id,

        **user_filter

    })


    if not saving:

        return jsonify({

            "success": False,
            "error": "Saving not found."

        }), 404


    # ============================================================
    # GET DESTINATION ACCOUNT
    # ============================================================

    account = mongo.db.accounts.find_one({

        "_id": account_obj_id,

        **user_filter

    })


    if not account:

        return jsonify({

            "success": False,
            "error": "Destination account not found."

        }), 404


    # ============================================================
    # CURRENT BALANCES
    # ============================================================

    saving_balance = float(

        saving.get(
            "current_balance",
            0
        ) or 0

    )


    account_balance = float(

        account.get(
            "balance",
            0
        ) or 0

    )


    # ============================================================
    # CHECK SAVING BALANCE
    # ============================================================

    if amount > saving_balance:

        return jsonify({

            "success": False,

            "error":
                "Insufficient saving balance. "
                f"Available "
                f"{saving.get('currency', 'USD')} "
                f"{saving_balance:,.2f}"

        }), 400


    # ============================================================
    # NAMES
    # ============================================================

    saving_name = (

        saving.get("name")

        or saving.get("saving_name")

        or saving.get("title")

        or "Saving"

    )


    account_name = (

        account.get("name")

        or account.get("account_name")

        or "Unknown Account"

    )


    # ============================================================
    # CURRENCY
    # ============================================================

    currency = (

        saving.get("currency")

        or account.get("currency")

        or "USD"

    )


    # ============================================================
    # REFERENCE NUMBER
    # ============================================================

    reference_no = (

        "SAV-"

        +

        datetime.utcnow().strftime(
            "%Y%m%d%H%M%S"
        )

        +

        "-"

        +

        secrets.token_hex(3).upper()

    )


    # ============================================================
    # BALANCES BEFORE
    # ============================================================

    saving_balance_before = saving_balance

    account_balance_before = account_balance


    # ============================================================
    # BALANCES AFTER
    # ============================================================

    new_saving_balance = (

        saving_balance
        -
        amount

    )


    new_account_balance = (

        account_balance
        +
        amount

    )


    # ============================================================
    # STEP 1
    # REMOVE MONEY FROM SAVING
    # ============================================================

    saving_result = mongo.db.savings.update_one(

        {

            "_id": saving_obj_id,

            **user_filter,

            "current_balance": {
                "$gte": amount
            }

        },

        {

            "$inc": {

                "current_balance":
                    -amount

            },

            "$set": {

                "updated_at":
                    datetime.utcnow()

            }

        }

    )


    if saving_result.modified_count != 1:

        return jsonify({

            "success": False,

            "error":
                "Failed to remove money from saving."

        }), 500


    # ============================================================
    # STEP 2
    # ADD MONEY TO ACCOUNT
    # ============================================================

    account_result = mongo.db.accounts.update_one(

        {

            "_id": account_obj_id,

            **user_filter

        },

        {

            "$inc": {

                "balance":
                    amount

            },

            "$set": {

                "updated_at":
                    datetime.utcnow()

            }

        }

    )


    # ============================================================
    # ACCOUNT UPDATE FAILED → ROLLBACK SAVING
    # ============================================================

    if account_result.modified_count != 1:

        mongo.db.savings.update_one(

            {

                "_id":
                    saving_obj_id

            },

            {

                "$inc": {

                    "current_balance":
                        amount

                }

            }

        )


        return jsonify({

            "success": False,

            "error":
                "Failed to add money to destination account. "
                "Saving balance has been restored."

        }), 500


    # ============================================================
    # STEP 3
    # SAVE ONLY IN account_transfers
    # ============================================================

    try:

        transfer_result = mongo.db.account_transfers.insert_one({

            # ----------------------------------------------------
            # USER
            # ----------------------------------------------------

            "user_id":
                user_id,


            # ----------------------------------------------------
            # TRANSFER TYPE
            # ----------------------------------------------------

            "transfer_type":
                "saving_to_account",


            # ----------------------------------------------------
            # DIRECTION
            # ----------------------------------------------------

            "direction":
                "withdraw",


            # ----------------------------------------------------
            # SOURCE SAVING
            # ----------------------------------------------------

            "from_saving":
                saving_obj_id,

            "from_saving_name":
                saving_name,


            # ----------------------------------------------------
            # DESTINATION ACCOUNT
            # ----------------------------------------------------

            "to_account":
                account_obj_id,

            "to_account_name":
                account_name,


            # ----------------------------------------------------
            # AMOUNT
            # ----------------------------------------------------

            "amount":
                amount,


            # ----------------------------------------------------
            # CURRENCY
            # ----------------------------------------------------

            "currency":
                currency,


            # ----------------------------------------------------
            # STATUS
            # ----------------------------------------------------

            "status":
                "completed",


            # ----------------------------------------------------
            # REFERENCE
            # ----------------------------------------------------

            "reference":
                reference_no,

            "reference_no":
                reference_no,


            # ----------------------------------------------------
            # DESCRIPTION
            # ----------------------------------------------------

            "description":
                "Saving withdrawal to account",


            # ----------------------------------------------------
            # BALANCES
            # ----------------------------------------------------

            "saving_balance_before":
                saving_balance_before,

            "saving_balance_after":
                new_saving_balance,

            "account_balance_before":
                account_balance_before,

            "account_balance_after":
                new_account_balance,


            # ----------------------------------------------------
            # DATE
            # ----------------------------------------------------

            "created_at":
                datetime.utcnow(),

            "updated_at":
                datetime.utcnow()

        })


    except Exception as transfer_error:

        print(
            "Saving withdrawal history error:",
            transfer_error
        )


        # ========================================================
        # ROLLBACK ACCOUNT
        # ========================================================

        mongo.db.accounts.update_one(

            {
                "_id":
                    account_obj_id
            },

            {

                "$inc": {

                    "balance":
                        -amount

                }

            }

        )


        # ========================================================
        # ROLLBACK SAVING
        # ========================================================

        mongo.db.savings.update_one(

            {
                "_id":
                    saving_obj_id
            },

            {

                "$inc": {

                    "current_balance":
                        amount

                }

            }

        )


        return jsonify({

            "success": False,

            "error":
                "Withdrawal could not be recorded. "
                "The transaction was rolled back."

        }), 500


    # ============================================================
    # SUCCESS
    # ============================================================

    return jsonify({

        "success": True,

        "message":
            "Money moved from Saving → Account successfully.",

        "reference":
            reference_no,

        "amount":
            amount,

        "currency":
            currency,

        "saving":
            saving_name,

        "account":
            account_name,

        "saving_balance":
            new_saving_balance,

        "account_balance":
            new_account_balance

    }), 200

