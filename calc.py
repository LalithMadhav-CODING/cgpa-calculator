
from statistics import mean
from pathlib import Path
import matplotlib.pyplot as plt

SUBJECT_CREDITS = [4,4,4,4,2,2]
TOTAL_CREDITS = sum(SUBJECT_CREDITS)

def marks_to_grade_point(mark, class_avg=None):
    if mark is None:
        return 0
    if mark >= 85:
        gp = 10
    elif mark >= 75:
        gp = 9
    elif mark >= 65:
        gp = 8
    elif mark >= 55:
        gp = 7
    elif mark >= 45:
        gp = 6
    elif mark >= 35:
        gp = 5
    else:
        gp = 0
    if class_avg is not None and mark is not None and mark >= class_avg + 8 and gp < 10:
        gp += 1
    return gp

def sgpa_for_marks(marks_row, class_avg=None):
    total_points = 0
    for m, c in zip(marks_row, SUBJECT_CREDITS):
        gp = marks_to_grade_point(m, class_avg)
        total_points += gp * c
    return round(total_points / TOTAL_CREDITS, 2)

def calculate_results(marks_history, class_averages, completed_semesters, total_semesters, target_cgpa):
    sgpas = []
    grade_points_sum = 0
    credits_so_far = 0
    history_cgpas = []
    for idx in range(len(marks_history)):
        sem_marks = marks_history[idx]
        cav = class_averages[idx] if idx < len(class_averages) else None
        sgpa = sgpa_for_marks(sem_marks, cav)
        sgpas.append(sgpa)
        grade_points_sum += sgpa * 1
        credits_so_far += 1
        curr_cgpa = round(grade_points_sum / credits_so_far, 2)
        history_cgpas.append(curr_cgpa)

    current_cgpa = history_cgpas[-1] if history_cgpas else 0.0
    remaining_semesters = total_semesters - completed_semesters
    if remaining_semesters <= 0:
        avg_sgpa_needed = 0.0
    else:
        total_points_needed = target_cgpa * total_semesters
        points_so_far = current_cgpa * completed_semesters
        remaining_points = max(0, total_points_needed - points_so_far)
        avg_sgpa_needed = round(remaining_points / remaining_semesters, 2)

    target_path = history_cgpas.copy()
    for i in range(remaining_semesters):
        prev_points = (target_path[-1] * (completed_semesters + i)) if target_path else 0
        new_cum = (prev_points + avg_sgpa_needed) / (completed_semesters + i + 1)
        target_path.append(round(new_cum, 2))

    future_semester_plans = []
    subj_strengths = []
    if marks_history:
        for subj_index in range(6):
            vals = [m[subj_index] for m in marks_history if m[subj_index] is not None]
            subj_strengths.append(mean(vals) if vals else 70)
    else:
        subj_strengths = [70]*6

    for sem in range(remaining_semesters):
        sem_plan = []
        desired_sgpa = avg_sgpa_needed if remaining_semesters>0 else 0
        gp_to_mark = {10:92,9:82,8:72,7:62,6:52,5:42,0:20}
        base_gp = int(round(desired_sgpa))
        base_mark = gp_to_mark.get(base_gp, 60)
        for subj_index in range(6):
            strength = subj_strengths[subj_index]
            blended = strength * 0.4 + base_mark * 0.6
            target_mark = min(92, blended + 5)
            if subj_index % 3 == 0:
                target_mark -= 3
            else:
                target_mark += 2
            target_mark = max(25, min(92, round(target_mark)))
            sem_plan.append({'subject_index': subj_index+1, 'target_mark': target_mark, 'credit': SUBJECT_CREDITS[subj_index]})
        future_semester_plans.append({'semester_offset': sem+1, 'desired_sgpa': desired_sgpa, 'subjects': sem_plan})

    context = {
        'completed_semesters': completed_semesters,
        'total_semesters': total_semesters,
        'target_cgpa': target_cgpa,
        'current_cgpa': current_cgpa,
        'history_sgpas': sgpas,
        'history_cgpas': history_cgpas,
        'avg_sgpa_needed': avg_sgpa_needed,
        'future_plans': future_semester_plans,
        'target_path': target_path
    }
    return context

def generate_graph_png(history_cgpas, target_path, out_path):
    plt.figure(figsize=(6,3))
    x_hist = list(range(1, len(history_cgpas)+1))
    x_target = list(range(1, len(target_path)+1))
    plt.plot(x_hist, history_cgpas, marker='o', label='Actual CGPA Path')
    plt.plot(x_target, target_path, marker='x', linestyle='--', label='Projected Path')
    plt.xlabel('Semester')
    plt.ylabel('CGPA')
    plt.ylim(0,10)
    plt.xticks(range(1, max(len(target_path), len(x_hist))+1))
    plt.legend()
    plt.tight_layout()
    outp = Path(out_path)
    outp.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(outp, dpi=150)
    plt.close()
