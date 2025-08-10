from flask import Flask, render_template, request, redirect, url_for, flash
import math

app = Flask(__name__)
app.secret_key = "dev"  # required for flash()

# -------------------------
# Configuration / Constants
# -------------------------
GRADE_POINTS = {"O": 10, "A": 9, "B": 8, "C": 7, "D": 6, "E": 5, "F": 0}
GRADE_ORDER = ["O", "A", "B", "C", "D", "E", "F"]

# Defaults used across the app
DEFAULT_SUBJECTS_PER_SEM = 6
DEFAULT_TWO_CREDIT = 1
DEFAULT_TOTAL_SEMS = 8
PER_SEM_CREDITS = 20  # used for some prior-work approximations (kept for compatibility)

# -------------------------
# Utility / parsing helpers
# -------------------------
def safe_float(x, default=0.0):
    """Parse float, return default on failure."""
    try:
        if x is None:
            return default
        s = str(x).strip()
        return float(s) if s != "" else default
    except Exception:
        return default


def safe_int(x, default=0):
    """Parse int, return default on failure."""
    try:
        if x is None:
            return default
        s = str(x).strip()
        return int(s) if s != "" else default
    except Exception:
        return default


# -------------------------
# Grading helpers
# -------------------------
def marks_to_grade(mark):
    """Return grade label for a numeric mark (0-100).
       Thresholds:
         O: 90+
         A: 80-89.99
         B: 70-79.99
         C: 60-69.99
         D: 50-59.99
         E: 40-49.99
         F: <40
    """
    if mark is None:
        return "F"
    try:
        m = float(mark)
    except Exception:
        return "F"
    if m >= 90:
        return "O"
    if m >= 80:
        return "A"
    if m >= 70:
        return "B"
    if m >= 60:
        return "C"
    if m >= 50:
        return "D"
    if m >= 40:
        return "E"
    return "F"


# -------------------------
# Core math helpers
# -------------------------
def calculate_max_possible_cgpa(current_cgpa, completed_semesters, total_semesters):
    """
    Returns the maximum achievable CGPA (per-sem-average interpretation)
    given current_cgpa over completed_semesters and the assumption that all
    future semester SGPAs could be 10.0.
    """
    if total_semesters <= 0:
        return 0.0
    points_so_far = current_cgpa * completed_semesters
    remaining_semesters = total_semesters - completed_semesters
    if remaining_semesters <= 0:
        # No future semesters; max is simply current overall average (current_cgpa)
        return current_cgpa
    max_additional_points = 10.0 * remaining_semesters
    max_total_points = points_so_far + max_additional_points
    max_possible_cgpa = max_total_points / total_semesters
    return max_possible_cgpa


def clamp(value, lo, hi):
    return max(lo, min(hi, value))


# -------------------------
# Target planning algorithm
# -------------------------
def generate_realistic_target_for_sem(target_sgpa, credit_list):
    """
    Greedy algorithm to assign grade labels to subjects in a semester
    so that the weighted average (by credits) reaches target_sgpa.

    - Baseline = 'B' (8 points) for all subjects initially.
    - Ensure at least min_o 'O' grades (or as many as possible up to max_o).
    - Prefer giving 'O' to higher-credit subjects first.
    - Then upgrade other subjects to 'A' as needed.
    - Attempt to respect a soft cap of max_o O's.

    Returns: list of dicts: { "subject_index": i+1, "grade": LABEL, "credit": credit_list[i] }
    """
    n = len(credit_list)
    if n == 0:
        return []

    # Pair credits with index and sort descending so we prefer higher-credit subjects
    credits_with_idx = sorted([(c, i) for i, c in enumerate(credit_list)], key=lambda x: -x[0])
    total_credits = sum(credit_list) if sum(credit_list) > 0 else 1  # avoid zero

    needed_points = target_sgpa * total_credits

    # Start all subjects as 'B' (8)
    base_gp = 8
    assigned = [None] * n
    current_points = 0.0
    for c, idx in credits_with_idx:
        assigned[idx] = "B"
        current_points += base_gp * c

    # Ensure some 'O's to push average upward (min 3 or less)
    min_o = min(3, n)
    max_o = min(6, n)
    for k in range(min_o):
        c, idx = credits_with_idx[k]
        current_points -= base_gp * c
        current_points += GRADE_POINTS["O"] * c
        assigned[idx] = "O"

    # Upgrade non-O subjects to 'A' iteratively until requirement met
    remaining = [(c, idx) for (c, idx) in credits_with_idx if assigned[idx] != "O"]
    ri = 0
    while current_points < needed_points - 1e-6 and ri < len(remaining):
        c, idx = remaining[ri]
        current_points -= base_gp * c
        current_points += GRADE_POINTS["A"] * c
        assigned[idx] = "A"
        ri += 1

    # If still short, convert additional non-O to O (respecting max_o)
    if current_points < needed_points - 1e-6:
        non_o = [(c, idx) for (c, idx) in credits_with_idx if assigned[idx] != "O"]
        for c, idx in non_o:
            if sum(1 for a in assigned if a == "O") >= max_o:
                break
            current_points -= GRADE_POINTS[assigned[idx]] * c
            current_points += GRADE_POINTS["O"] * c
            assigned[idx] = "O"
            if current_points >= needed_points - 1e-6:
                break

    # Last-resort: upgrade remaining 'C'/'D'/etc to 'A' until meet target
    if current_points < needed_points - 1e-6:
        for c, idx in credits_with_idx:
            if current_points >= needed_points - 1e-6:
                break
            if assigned[idx] not in ("O", "A"):
                current_points -= GRADE_POINTS[assigned[idx]] * c
                current_points += GRADE_POINTS["A"] * c
                assigned[idx] = "A"

    # Build return structure
    result = []
    for i, g in enumerate(assigned):
        result.append({"subject_index": i + 1, "grade": g, "credit": credit_list[i]})
    return result


# -------------------------
# Flask routes
# -------------------------
@app.route("/")
def index():
    """Render the index page with default values."""
    return render_template(
        "index.html",
        default_subjects=DEFAULT_SUBJECTS_PER_SEM,
        default_two_credit=DEFAULT_TWO_CREDIT,
        default_total_semesters=DEFAULT_TOTAL_SEMS,
    )


@app.route("/calculate", methods=["POST"])
def calculate():
    """
    Main calculation endpoint.
    - Parse inputs safely
    - Compute per-semester SGPAs for future semesters from form fields
    - Detect if goal CGPA is unreachable and compute max achievable CGPA
    - Auto-fill empty future semesters with target SGPA
    - Compute suggestions (grade targets) using the greedy algorithm
    - Render results
    """
    # -------------------------
    # Parse & validate inputs
    # -------------------------
    # Current CGPA
    try:
        current_cgpa = float(request.form.get("current_cgpa", "").strip())
    except Exception:
        flash("Please enter a valid Current CGPA (number).")
        return redirect(url_for("index"))

    # Completed semesters
    try:
        completed_semesters = int(request.form.get("completed_semesters", "").strip())
    except Exception:
        flash("Please enter a valid number of completed semesters.")
        return redirect(url_for("index"))

    # Total semesters (fallback to default)
    total_semesters = safe_int(request.form.get("total_semesters", DEFAULT_TOTAL_SEMS), DEFAULT_TOTAL_SEMS)

    # Goal CGPA
    try:
        goal_cgpa = float(request.form.get("goal_cgpa", "9.0"))
    except Exception:
        goal_cgpa = 9.0

    # Basic validation
    if completed_semesters < 0 or completed_semesters >= total_semesters:
        flash("Completed semesters must be >= 0 and less than total semesters.")
        return redirect(url_for("index"))

    remaining_semesters_count = total_semesters - completed_semesters
    if remaining_semesters_count <= 0:
        flash("No future semesters to plan.")
        return redirect(url_for("index"))

    # -------------------------
    # Feasibility check: can requested goal be reached?
    # -------------------------
    points_so_far = current_cgpa * completed_semesters
    max_possible_cgpa = calculate_max_possible_cgpa(current_cgpa, completed_semesters, total_semesters)
    max_possible_cgpa_rounded = round(max_possible_cgpa, 2)

    goal_unreachable = False
    effective_goal_cgpa = goal_cgpa

    if goal_cgpa > max_possible_cgpa + 1e-9:
        goal_unreachable = True
        effective_goal_cgpa = max_possible_cgpa  # use achievable max as planning target

    # -------------------------
    # Determine average SGPA needed per remaining semester (baseline)
    # -------------------------
    total_points_needed = effective_goal_cgpa * total_semesters
    remaining_points_needed = total_points_needed - points_so_far
    avg_sgpa_needed = remaining_points_needed / remaining_semesters_count if remaining_semesters_count > 0 else 0.0
    avg_sgpa_needed = clamp(avg_sgpa_needed, 0.0, 10.0)

    # -------------------------
    # Read future semester form fields and compute SGPAs
    # -------------------------
    future_semesters_results = []
    future_sgpas = []

    start_sem = completed_semesters + 1
    end_sem = total_semesters

    for sem in range(start_sem, end_sem + 1):
        # Subject count — support both naming variants
        subj_count_raw = request.form.get(f"subjects_count_sem{sem}", "").strip()
        if subj_count_raw == "":
            subj_count_raw = request.form.get(f"subjects_{sem}", "").strip()
        subj_count = safe_int(subj_count_raw, DEFAULT_SUBJECTS_PER_SEM)
        if subj_count <= 0:
            subj_count = DEFAULT_SUBJECTS_PER_SEM

        # Two-credit count (older forms may include this)
        two_credit_raw = request.form.get(f"two_credit_count_sem{sem}", "").strip()
        if two_credit_raw == "":
            two_credit_raw = request.form.get(f"two_credit_count_{sem}", "").strip()
        two_credit_count = safe_int(two_credit_raw, DEFAULT_TWO_CREDIT)
        if two_credit_count > subj_count:
            two_credit_count = subj_count
        four_credit_count = subj_count - two_credit_count

        subjects = []
        sem_total_points = 0.0
        sem_total_credits = 0

        # detect whether the user entered anything for this semester at all
        semester_has_any_input = False

        for subj in range(1, subj_count + 1):
            # Credit for the subject (explicit select preferred)
            credit_field = request.form.get(f"sem{sem}_subj{subj}_credits", "").strip()
            if credit_field != "":
                try:
                    credit = int(credit_field)
                except Exception:
                    credit = 4 if subj <= four_credit_count else 2
            else:
                credit = 4 if subj <= four_credit_count else 2

            # Mode: 'marks' or 'grade'
            mode = request.form.get(f"sem{sem}_subj{subj}_mode", "marks")

            # Read weights (support both _w and _weight naming)
            mid_w_raw = request.form.get(f"sem{sem}_subj{subj}_mid_w", "").strip()
            if mid_w_raw == "":
                mid_w_raw = request.form.get(f"sem{sem}_subj{subj}_mid_weight", "").strip()
            end_w_raw = request.form.get(f"sem{sem}_subj{subj}_end_w", "").strip()
            if end_w_raw == "":
                end_w_raw = request.form.get(f"sem{sem}_subj{subj}_end_weight", "").strip()

            mid_w = safe_float(mid_w_raw, 40.0)
            end_w = safe_float(end_w_raw, 60.0)
            if (mid_w + end_w) > 100.0:
                end_w = max(0.0, 100.0 - mid_w)

            grade_label = None
            grade_point = 0.0
            gp_input = None
            mid_marks = None
            end_marks = None

            if mode == "grade":
                gp_raw = request.form.get(f"sem{sem}_subj{subj}_gp", "").strip()
                if gp_raw == "":
                    gp_raw = request.form.get(f"sem{sem}_subj{subj}_grade", "").strip()
                # if the user switched to grade mode, that's an input
                if gp_raw != "":
                    semester_has_any_input = True
                gp = safe_float(gp_raw, 0.0)
                gp = clamp(gp, 0.0, 10.0)
                grade_point = gp
                gp_input = gp
                # map numeric gp back to label for display
                if gp >= 9.5:
                    grade_label = "O"
                elif gp >= 8.5:
                    grade_label = "A"
                elif gp >= 7.5:
                    grade_label = "B"
                elif gp >= 6.5:
                    grade_label = "C"
                elif gp >= 5.5:
                    grade_label = "D"
                elif gp >= 4.5:
                    grade_label = "E"
                else:
                    grade_label = "F"
            else:
                # marks mode
                mid_marks_raw = request.form.get(f"sem{sem}_subj{subj}_mid_marks", "").strip()
                end_marks_raw = request.form.get(f"sem{sem}_subj{subj}_end_marks", "").strip()
                # detect if user entered anything for marks for this subject
                if mid_marks_raw != "" or end_marks_raw != "":
                    semester_has_any_input = True
                try:
                    mid_marks = float(mid_marks_raw) if mid_marks_raw != "" else None
                except Exception:
                    mid_marks = None
                try:
                    end_marks = float(end_marks_raw) if end_marks_raw != "" else None
                except Exception:
                    end_marks = None

                numerator = 0.0
                denom = 0.0
                if mid_marks is not None:
                    numerator += mid_marks * mid_w
                    denom += mid_w
                if end_marks is not None:
                    numerator += end_marks * end_w
                    denom += end_w
                combined_mark = numerator / denom if denom > 0 else None
                grade_label = marks_to_grade(combined_mark) if combined_mark is not None else "F"
                grade_point = GRADE_POINTS.get(grade_label, 0)

            sem_total_points += grade_point * credit
            sem_total_credits += credit

            subjects.append({
                "index": subj,
                "credit": credit,
                "mode": mode,
                "grade_label": grade_label,
                "grade_point": grade_point,
                "mid_w": mid_w,
                "end_w": end_w,
                "mid_marks": mid_marks if mode == "marks" else None,
                "end_marks": end_marks if mode == "marks" else None,
                "gp_input": gp_input if mode == "grade" else None
            })

        # If the user entered nothing for the whole semester, auto-fill the semester SGPA
        if not semester_has_any_input:
            sem_sgpa = round(avg_sgpa_needed, 2)  # auto-fill with the computed per-sem target (<=10)
            auto_filled = True
        else:
            sem_sgpa = round(sem_total_points / sem_total_credits, 2) if sem_total_credits > 0 else 0.0
            auto_filled = False

        future_sgpas.append(sem_sgpa)
        future_semesters_results.append({
            "semester": sem,
            "subjects": subjects,
            "sgpa": sem_sgpa,
            "credits": sem_total_credits,
            "auto_filled": auto_filled
        })

    # -------------------------
    # Predicted CGPA (per-sem average method preserved for compatibility)
    # -------------------------
    total_sgpa_sum = (current_cgpa * completed_semesters) + sum(future_sgpas)
    predicted_cgpa = round(total_sgpa_sum / total_semesters, 2)

    # -------------------------
    # --- NEW: only show semesters the user entered in the "Future Semester Details" block
    # -------------------------
    # future_semesters_results is the full list (auto-filled or user-entered).
    # Build a filtered list with only user-entered semesters:
    future_semesters_entered = [fs for fs in future_semesters_results if not fs.get("auto_filled", False)]

    # -------------------------
    # Suggestions: create a per-semester plan
    # Use the effective (possibly reduced) goal for the target calculation.
    # -------------------------
    suggestions = []
    for fs in future_semesters_results:
        credit_list = [s["credit"] for s in fs["subjects"]]
        target_sgpa = avg_sgpa_needed  # same per-sem baseline target
        plan = generate_realistic_target_for_sem(target_sgpa, credit_list)
        suggestions.append({
            "semester": fs["semester"],
            "target_sgpa": target_sgpa,
            "targets": plan
        })

    # -------------------------
    # Render results and pass flags for "goal unreachable"
    # -------------------------
    return render_template(
        "results.html",
        current_cgpa=current_cgpa,
        completed_semesters=completed_semesters,
        total_semesters=total_semesters,
        goal_cgpa=goal_cgpa,
        effective_goal_cgpa=round(effective_goal_cgpa, 2),
        goal_unreachable=goal_unreachable,
        max_possible_cgpa=max_possible_cgpa_rounded,
        future_semesters=future_semesters_results,
        future_semesters_entered=future_semesters_entered,  # <--- newly added
        predicted_cgpa=predicted_cgpa,
        suggestions=suggestions,
    )


# -------------------------
# Entrypoint
# -------------------------
if __name__ == "__main__":
    app.run(debug=True)
