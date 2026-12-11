"""
jobs_manager.py
------------------
Manage job_interests (saved searches) and run the daily fetch cycle:
distinct active (role, location) pairs -> search_jobs (every page) -> store_jobs (filter, de-duplicate)
-> enrich once -> cleanup_stale_jobs.
"""

import time
from datetime import datetime, timedelta, timezone
import psycopg2
from dateutil import parser as date_parser
from job_hunt_agent.search_agent import search_jobs, store_jobs, enrich_pending_jobs
from job_hunt_agent.theirstack_agent import fetch_theirstack, last_run_started, uses_theirstack

# The scheduled fetch reads every page JSearch has for the window (10 jobs a
# page), stopping early once a page comes back empty. One page used to be the
# limit, which silently dropped everything after the first 10 jobs.
MAX_PAGES = 5
# How far back it searches: a week normally (runs are 2 days apart; the rest is
# slack for postings that reach JSearch late), a month after a missed run
WEEK_WINDOW_MAX_GAP_DAYS = 5


def daily_window(last_fetched_at: datetime | None, now: datetime) -> str:
    """The JSearch date_posted window that covers everything since the last fetch."""
    if last_fetched_at is None or now - last_fetched_at > timedelta(days=WEEK_WINDOW_MAX_GAP_DAYS):
        return "month"
    return "week"


def add_interest(user_id: int, role: str, country: str, city: str | None, conn) -> dict:
    """Declare a new interest. Re-activates it if it was previously removed/paused.
    Returns {'pair_is_new': bool} so caller knows whether to trigger backfill."""
    
    # Clean inputs in Python
    role_clean = role.strip().lower() if role else role
    country_clean = country.strip().lower() if country else country
    city_clean = city.strip().lower() if city else None

    cur = conn.cursor()

    # Check if pair was already backfilled
    cur.execute("""
        SELECT 1 FROM job_interests
        WHERE user_id = %s 
          AND role = %s 
          AND country = %s 
          AND city IS NOT DISTINCT FROM %s 
          AND backfilled = TRUE
        LIMIT 1
    """, (user_id, role_clean, country_clean, city_clean))
    
    pair_already_backfilled = cur.fetchone() is not None

    # Upsert relying on the named UNIQUE constraint
    cur.execute("""
        INSERT INTO job_interests (user_id, role, country, city, status, backfilled)
        VALUES (%s, %s, %s, %s, 'active', %s)
        ON CONFLICT (user_id, role, country, city)
        DO UPDATE SET status = 'active'
        RETURNING interest_id
    """, (user_id, role_clean, country_clean, city_clean, pair_already_backfilled))
    
    conn.commit()
    cur.close()

    return {"pair_is_new": not pair_already_backfilled}


def remove_interest(user_id: int, role: str, country: str, city: str | None, conn) -> None:
    role = role.strip().lower() if role else role
    country = country.strip().lower() if country else country
    city = city.strip().lower() if city else None

    cur = conn.cursor()
    cur.execute("""
        UPDATE job_interests SET status = 'removed'
        WHERE user_id = %s AND role = %s AND country = %s AND city IS NOT DISTINCT FROM %s
    """, (user_id, role, country, city))
    conn.commit()
    cur.close()


def get_distinct_active_pairs(conn) -> list[tuple[str, str, str | None, datetime | None]]:
    """(role, country, city, when it was last fetched) for each active interest."""
    cur = conn.cursor()
    cur.execute("""
        SELECT role, country, city, MIN(last_fetched_at)
        FROM job_interests WHERE status = 'active'
        GROUP BY role, country, city
    """)
    pairs = cur.fetchall()
    cur.close()
    return pairs


def mark_fetched(conn, pairs) -> None:
    cur = conn.cursor()
    for role, country, city, *_ in pairs:
        cur.execute("""
            UPDATE job_interests SET last_fetched_at = NOW()
            WHERE role = %s AND country = %s AND city IS NOT DISTINCT FROM %s
        """, (role, country, city))
    conn.commit()
    cur.close()


def backfill_new_pair(role: str, country: str, city: str | None, conn) -> None:
    role = role.strip().lower() if role else role
    country = country.strip().lower() if country else country
    city = city.strip().lower() if city else None

    if uses_theirstack(country):
        # The month so far, skipping jobs already stored, so none is paid for twice
        print(f"Backfilling from TheirStack: {role} in {country}")
        fetch_theirstack([(role, country, city)], conn, run_type="theirstack_backfill")
        cur = conn.cursor()
        cur.execute("""
            UPDATE job_interests SET backfilled = TRUE, last_fetched_at = NOW()
            WHERE role = %s AND country = %s AND city IS NOT DISTINCT FROM %s
        """, (role, country, city))
        conn.commit()
        cur.close()
        enrich_pending_jobs(conn)
        return

    print(f"Backfilling: {role} in {city + ', ' if city else ''}{country}")
    start = time.time()
    num_pages = 5
    date_posted = "month"

    try:
        jobs = search_jobs(role=role, country=country, city=city, num_pages=num_pages, date_posted=date_posted)
        new_count = store_jobs(jobs, role, conn)
        log_fetch(conn, "backfill", role, country, city, num_pages, date_posted,
                   num_jobs_found=len(jobs), num_jobs_new=new_count,
                   duration_seconds=round(time.time() - start, 2))
    except Exception as e:
        log_fetch(conn, "backfill", role, country, city, num_pages, date_posted,
                   status="failed", error_message=str(e),
                   duration_seconds=round(time.time() - start, 2))
        raise

    cur = conn.cursor()
    cur.execute("""
        UPDATE job_interests SET backfilled = TRUE, last_fetched_at = NOW()
        WHERE role = %s AND country = %s AND city IS NOT DISTINCT FROM %s
    """, (role, country, city))
    conn.commit()
    cur.close()

    enrich_pending_jobs(conn)


def run_daily_fetch(conn) -> None:
    all_pairs = get_distinct_active_pairs(conn)
    print(f"Fetching daily jobs for {len(all_pairs)} distinct interest pair(s)")

    # Countries JSearch doesn't cover go to TheirStack, all in one request
    theirstack_pairs = [p for p in all_pairs if uses_theirstack(p[1])]
    pairs = [p for p in all_pairs if not uses_theirstack(p[1])]
    if theirstack_pairs:
        try:
            fetch_theirstack(theirstack_pairs, conn, since=last_run_started(conn))
            mark_fetched(conn, theirstack_pairs)
        except Exception as e:
            print(f"TheirStack fetch failed: {e}")

    for role, country, city, last_fetched_at in pairs:
        start = time.time()
        window = daily_window(last_fetched_at, datetime.now(timezone.utc))
        try:
            jobs = search_jobs(role=role, country=country, city=city, num_pages=MAX_PAGES, date_posted=window)
            new_count = store_jobs(jobs, role, conn)
            log_fetch(conn, "daily_search", role, country, city, num_pages=MAX_PAGES, date_posted=window,
                       num_jobs_found=len(jobs), num_jobs_new=new_count,
                       duration_seconds=round(time.time() - start, 2))
            if len(jobs) >= MAX_PAGES * 10:
                print(f"Warning: '{role}' filled all {MAX_PAGES} pages; some jobs may be beyond them")
        except Exception as e:
            log_fetch(conn, "daily_search", role, country, city, num_pages=MAX_PAGES, date_posted=window,
                       status="failed", error_message=str(e),
                       duration_seconds=round(time.time() - start, 2))
            continue

        cur = conn.cursor()
        cur.execute("""
            UPDATE job_interests SET last_fetched_at = NOW()
            WHERE role = %s AND country = %s AND city IS NOT DISTINCT FROM %s
        """, (role, country, city))
        conn.commit()
        cur.close()

    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM jobs WHERE enrichment_status IN ('pending', 'failed') AND enrichment_attempts < 5")
    pending_count = cur.fetchone()[0]
    cur.close()

    start = time.time()
    gemini_calls = enrich_pending_jobs(conn)
    log_fetch(conn, "enrichment", num_jobs_found=pending_count,
               num_gemini_calls=gemini_calls,
               duration_seconds=round(time.time() - start, 2))

    start = time.time()
    removed_count = cleanup_stale_jobs(conn)
    log_fetch(conn, "cleanup", num_jobs_found=removed_count,
               duration_seconds=round(time.time() - start, 2))


def is_deadline_stale(deadline_str: str | None, cutoff: datetime) -> bool:
    """True only when the free-text deadline parses to a date before cutoff.
    Unparsable text ("rolling basis", "ASAP") is left alone rather than guessed at."""
    if not deadline_str:
        return False
    try:
        parsed = date_parser.parse(deadline_str, fuzzy=True)
    except (ValueError, TypeError, OverflowError):
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed < cutoff


def cleanup_stale_jobs(conn) -> int:
    """
    Removes jobs that are stale by any of:
      - job_offer_expiration_datetime_utc has already passed
      - job_posted_at_datetime_utc is more than 3 months old
      - application_deadline (free-text, LLM-extracted) was more than 1 week ago

    The first two live in proper TIMESTAMP columns, so they're deleted directly in SQL.
    application_deadline is unstructured text from Gemini (no enforced format), so it's
    parsed in Python with dateutil instead of risking a SQL ::date cast crashing on a
    row like "rolling basis" or "ASAP". Unparsable strings are left alone, not guessed at.

    Returns total number of jobs removed.
    """
    cur = conn.cursor()

    # Conditions 1 & 2: safe to do directly in SQL, proper timestamp columns
    cur.execute("""
        DELETE FROM jobs
        WHERE job_offer_expiration_datetime_utc < NOW()
           OR job_posted_at_datetime_utc < NOW() - INTERVAL '3 months'
        RETURNING job_id
    """)
    removed_by_sql = cur.fetchall()
    conn.commit()

    # Condition 3: application_deadline is free text -- parse defensively in Python
    cur.execute("""
        SELECT job_id, application_deadline FROM jobs
        WHERE application_deadline IS NOT NULL
    """)
    rows = cur.fetchall()

    cutoff = datetime.now(timezone.utc) - timedelta(weeks=1)
    stale_ids = [job_id for job_id, deadline_str in rows if is_deadline_stale(deadline_str, cutoff)]

    if stale_ids:
        cur.execute("DELETE FROM jobs WHERE job_id = ANY(%s)", (stale_ids,))
        conn.commit()

    cur.close()

    total_removed = len(removed_by_sql) + len(stale_ids)
    print(f"Cleanup: removed {total_removed} stale job(s) "
          f"({len(removed_by_sql)} by expiration/age, {len(stale_ids)} by deadline)")
    return total_removed


def log_fetch(conn, run_type, role=None, country=None, city=None, num_pages=None,
              date_posted=None, num_jobs_found=None, num_jobs_new=None,
              num_gemini_calls=None, status="success", error_message=None,
              duration_seconds=None):
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO fetch_logs (
            run_type, role, country, city, num_pages, date_posted,
            num_jobs_found, num_jobs_new, num_gemini_calls,
            status, error_message, duration_seconds
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (run_type, role, country, city, num_pages, date_posted,
          num_jobs_found, num_jobs_new, num_gemini_calls,
          status, error_message, duration_seconds))
    conn.commit()
    cur.close()


if __name__ == "__main__":
    import os
    DATABASE_URL = os.environ["DATABASE_URL"]
    conn = psycopg2.connect(DATABASE_URL)
    ROLE = "Data Engineer intern"# OR "Machine Learning Engineer intern" OR "AI Infrastructure intern" OR "Data Engineer intern")'
    #ROLE = "data science intern"
    COUNTRY = "Singapore"
    CITY = None # Singapore = None

    result = add_interest(user_id=1, role=ROLE, country=COUNTRY, city=CITY, conn=conn)
    if result["pair_is_new"]:
        backfill_new_pair(ROLE, COUNTRY, CITY, conn)

    #run_daily_fetch(conn)

    conn.close()