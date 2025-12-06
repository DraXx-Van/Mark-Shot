from flask import Flask, request, jsonify, render_template_string
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from datetime import datetime

app = Flask(__name__)

# ------------------------------------------------------------------
# Student data
# ------------------------------------------------------------------
STUDENT_DATA = [
    {"prn": "MU0341120240232993", "name": "Sian",     "dob": "23/07/2006"},
    {"prn": "MU0341120240231426", "name": "Dakshat", "dob": "13/08/2006"},
    {"prn": "MU0341120240231437", "name": "Dan",     "dob": "29/10/2006"},
    {"prn": "MU0341120240233004", "name": "Evans",   "dob": "26/01/2007"},
    {"prn": "MU0341120240233008", "name": "Shannon", "dob": "09/10/2006"},
    {"prn": "MU0341120240232988", "name": "Smith",   "dob": "30/11/2006"},
    {"prn": "MU0341120240233098", "name": "Yug",     "dob": "13/05/2006"}
]

student_cache = {}

# ------------------------------------------------------------------
# Portal client
# ------------------------------------------------------------------
class CRCEPortalClient:
    def __init__(self):
        self.session = requests.Session()
        self.base_url = "https://crce-students.contineo.in/parents/"
        self.session.headers.update({
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/91.0.4472.124 Safari/537.36'
            )
        })

    def login(self, prn, dob):
        try:
            parts = dob.split('/')
            if len(parts) != 3:
                raise Exception("DOB must be in DD/MM/YYYY format")
            day, month, year = parts

            login_page_url = self.base_url
            response = self.session.get(login_page_url)
            if response.status_code != 200:
                raise Exception(f"Failed to access login page: {response.status_code}")

            soup = BeautifulSoup(response.content, 'html.parser')
            form = soup.find('form', {'id': 'login-form'})
            if not form:
                form = soup.find('form')
                if not form:
                    raise Exception("Could not find login form in the page")

            action = form.get('action', '')
            login_url = urljoin(login_page_url, action) if action else login_page_url

            payload = {
                'username': prn,
                'dd': day.zfill(2),
                'mm': month.zfill(2),
                'yyyy': year,
                'option': 'com_user',
                'task': 'login',
            }

            inputs = form.find_all('input')
            for inp in inputs:
                name = inp.get('name')
                value = inp.get('value')
                type_attr = inp.get('type')
                if name == 'return' and value:
                    payload['return'] = value
                elif name and name in ['dd', 'mm', 'yyyy'] and value:
                    continue
                elif name and value and type_attr == 'hidden' and len(name) > 5 and value == "1":
                    payload[name] = value

            passwd_value = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
            payload['passwd'] = passwd_value

            payload['captcha-response'] = ''
            for inp in inputs:
                name = inp.get('name')
                if name and 'captcha' in name.lower():
                    payload[name] = ''

            login_response = self.session.post(login_url, data=payload)

            success_indicators = [
                "dashboard" in login_response.text.lower(),
                "home" in login_response.text.lower(),
                "logout" in login_response.text.lower(),
                "studentdashboard" in login_response.text.lower(),
                "last updated on" in login_response.text.lower()
            ]
            has_success_indicator = any(success_indicators)

            has_error_indicator = (
                "login failed" in login_response.text.lower()
                or "invalid username or password" in login_response.text.lower()
                or "attempts remaining" in login_response.text.lower()
            )

            if has_error_indicator and not has_success_indicator:
                raise Exception("Login failed - invalid credentials")
            elif login_response.status_code != 200 and not has_success_indicator:
                raise Exception(f"Login failed with status code: {login_response.status_code}")
            return True
        except Exception as e:
            raise e

    def get_dashboard_data(self):
        try:
            dashboard_url = (
                f"{self.base_url}"
                "index.php?option=com_studentdashboard&controller=studentdashboard&task=dashboard"
            )
            response = self.session.get(dashboard_url)
            if "dashboard" not in response.text.lower() and "logout" not in response.text.lower():
                raise Exception("Not properly logged in to access dashboard")
            if response.status_code != 200:
                raise Exception(f"Failed to access dashboard: {response.status_code}")

            soup = BeautifulSoup(response.content, 'html.parser')

            # student info
            student_info_div = soup.find('div', class_='cn-stu-data1')
            student_name = "Unknown"
            student_prn = "Unknown"
            if student_info_div:
                h3_tag = student_info_div.find('h3')
                if h3_tag:
                    student_name = h3_tag.get_text(strip=True)
                grey_bg_div = soup.find('div', class_='cn-grey-bg')
                if grey_bg_div:
                    h2_tag = grey_bg_div.find('h2')
                    if h2_tag:
                        student_prn = h2_tag.get_text(strip=True)

            course_info = ""
            grey_bg_div = soup.find('div', class_='cn-grey-bg')
            if grey_bg_div:
                p_tag = grey_bg_div.find('p')
                if p_tag:
                    course_info = p_tag.get_text(strip=True)

            # main registration table – course codes -> names
            all_tables = soup.find_all('table')
            course_info_map = {}
            main_table = soup.find(
                'table',
                class_='uk-table uk-table-striped uk-table-hover cn-pay-table uk-table-middle uk-table-responsive'
            )
            if not main_table:
                main_table = soup.find('table', {'class': lambda x: x and 'cn-pay-table' in x})
            if main_table:
                rows = main_table.find_all('tr')
                data_rows = rows[1:] if len(rows) > 1 else []
                for row in data_rows:
                    cells = [c.get_text(strip=True) for c in row.find_all(['td', 'th'])]
                    if cells and len(cells) >= 2:
                        code = cells[0] or ""
                        name = cells[1] or ""
                        if code:
                            course_info_map[code] = name

            # marks table (raw)
            marks_data = []
            for table in all_tables:
                caption = table.find('caption')
                if caption and 'Course registration - CIE and attendance status' in caption.get_text():
                    rows = table.find_all('tr')
                    if not rows:
                        break
                    header_cells = rows[0].find_all(['th', 'td'])
                    headers = [cell.get_text(strip=True) for cell in header_cells]
                    for row in rows[1:]:
                        cells = [cell.get_text(strip=True) for cell in row.find_all(['td', 'th'])]
                        if cells:
                            row_data = {}
                            for i, header in enumerate(headers):
                                row_data[header] = cells[i] if i < len(cells) else ""
                            marks_data.append(row_data)
                    break

            # detailed marks from bb.generate script
            script_tags = soup.find_all('script')
            detailed_marks = {}
            import re

            for script in script_tags:
                if script.string and 'bb.generate' in script.string and 'columns:' in script.string and 'MSE' in script.string:
                    script_content = script.string

                    columns_match = re.search(
                        r'columns:\s*\[([^\]]*?(?:\[[^\]]*\][^\]]*?)*?)\]',
                        script_content
                    )
                    if not columns_match:
                        continue
                    columns_str = columns_match.group(1)
                    column_pattern = r'\[([^\]]+?)\]'
                    column_matches = re.findall(column_pattern, columns_str)

                    categories_match = re.search(r'categories:\s*\[(.*?)\]', script_content)
                    subjects = []
                    if categories_match:
                        categories_str = categories_match.group(1)
                        subjects = [s.strip().strip('"\'') for s in categories_str.split(',')]

                    for col_match in column_matches:
                        col_data = [item.strip().strip('"\'') for item in col_match.split(',')]
                        if len(col_data) <= 1:
                            continue
                        exam_type = col_data[0]
                        values = col_data[1:]
                        for i, subject in enumerate(subjects):
                            if i >= len(values):
                                continue
                            value = values[i]
                            if value.lower().strip() == 'null' or value.strip() == '':
                                continue
                            if subject not in detailed_marks:
                                detailed_marks[subject] = {}
                            detailed_marks[subject][exam_type] = value

            # attach course names
            for subject_code, exam_data in detailed_marks.items():
                if subject_code in course_info_map and 'course_name' not in exam_data:
                    exam_data['course_name'] = course_info_map[subject_code]

            # ensure every course has an entry
            if main_table:
                rows = main_table.find_all('tr')
                data_rows = rows[1:] if len(rows) > 1 else []
                for row in data_rows:
                    cells = [c.get_text(strip=True) for c in row.find_all(['td', 'th'])]
                    if cells:
                        code = cells[0]
                        if code:
                            if code not in detailed_marks:
                                detailed_marks[code] = {}
                            if code in course_info_map and 'course_name' not in detailed_marks[code]:
                                detailed_marks[code]['course_name'] = course_info_map[code]

            # attendance
            attendance_map = {}
            for script in script_tags:
                if script.string and 'gaugeTypeMulti' in script.string and 'columns:' in script.string:
                    script_content = script.string
                    columns_match = re.search(
                        r'columns:\s*\[([^\]]*?(?:\[[^\]]*\][^\]]*?)*?)\]',
                        script_content,
                        re.DOTALL
                    )
                    if columns_match:
                        columns_content = columns_match.group(1)
                        course_pattern = r'\[\s*["\']([^"\']+)["\']\s*,\s*["\']?([^"\',\]]+?)["\']?\s*\]'
                        matches = re.findall(course_pattern, columns_content)
                        for course_code, attendance in matches:
                            attendance = attendance.strip().rstrip(',').strip().strip('"\'')
                            attendance_map[course_code] = attendance
                            detailed_marks.setdefault(course_code, {})['Attendance'] = attendance

            # fallback attendance from table
            if not main_table:
                main_table = soup.find('table', {'class': lambda x: x and 'cn-pay-table' in x})
            if main_table:
                rows = main_table.find_all('tr')
                if rows:
                    header_cells = rows[0].find_all(['th', 'td'])
                    headers = [cell.get_text(strip=True) for cell in header_cells]
                    for row in rows[1:]:
                        cells = [cell.get_text(strip=True) for cell in row.find_all(['td', 'th'])]
                        if not cells:
                            continue
                        row_data = {}
                        for i, header in enumerate(headers):
                            row_data[header] = cells[i] if i < len(cells) else ""
                        course_code = row_data.get('Course code') or row_data.get('Course Code', '')
                        attendance = row_data.get('Attendance %') or row_data.get('Attendance', '')
                        if course_code and attendance and attendance != 'N/A':
                            attendance_map[course_code] = attendance
                            detailed_marks.setdefault(course_code, {})
                            if 'Attendance' not in detailed_marks[course_code]:
                                detailed_marks[course_code]['Attendance'] = attendance

            for script in script_tags:
                if script.string and ('attendance' in script.string.lower() or 'gauge' in script.string.lower()):
                    json_pattern = r'["\']?([A-Z0-9]+?)["\']?\s*:\s*([0-9.]+)'
                    json_matches = re.findall(json_pattern, script.string)
                    for course_code, attendance in json_matches:
                        if len(course_code) >= 6:
                            attendance_map[course_code] = attendance
                            detailed_marks.setdefault(course_code, {})['Attendance'] = attendance

            for row_data in marks_data:
                course_code = row_data.get('Course code') or row_data.get('Course Code', '')
                if course_code and course_code in attendance_map:
                    row_data['Attendance'] = attendance_map[course_code]

            result = {
                'status': 'success',
                'student_info': {
                    'name': student_name,
                    'prn': student_prn,
                    'course_info': course_info
                },
                'marks_data': marks_data,
                'detailed_marks': detailed_marks,
                'course_info_map': course_info_map,
                'raw_content_length': len(response.text)
            }
            return result
        except Exception as e:
            raise e

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
def fetch_all_student_data():
    global student_cache
    client = CRCEPortalClient()
    for student in STUDENT_DATA:
        try:
            if student['prn'] in student_cache:
                continue
            success = client.login(student['prn'], student['dob'])
            if success:
                data = client.get_dashboard_data()
                student_cache[student['prn']] = {
                    'name': student['name'],
                    'prn': student['prn'],
                    'data': data
                }
            else:
                student_cache[student['prn']] = {
                    'name': student['name'],
                    'prn': student['prn'],
                    'data': {'error': 'Login failed'}
                }
        except Exception as e:
            student_cache[student['prn']] = {
                'name': student['name'],
                'prn': student['prn'],
                'data': {'error': str(e)}
            }

def calculate_overall_performance(detailed_marks):
    if not detailed_marks:
        return 0
    total_marks = 0
    total_subjects = 0
    for subject_code, exam_data in detailed_marks.items():
        subject_total = 0
        subject_count = 0
        for exam_type, mark in exam_data.items():
            if exam_type in ['course_name', 'Attendance']:
                continue
            if mark in ['', 'N/A', None]:
                continue
            try:
                subject_total += float(mark)
                subject_count += 1
            except ValueError:
                continue
        if subject_count > 0:
            total_marks += subject_total / subject_count
            total_subjects += 1
    return round(total_marks / total_subjects, 2) if total_subjects > 0 else 0

def calculate_average_attendance(detailed_marks):
    if not detailed_marks:
        return 0
    attendance_total = 0
    attendance_count = 0
    for subject_code, exam_data in detailed_marks.items():
        attendance = exam_data.get('Attendance')
        if attendance and attendance not in ['', 'N/A', None]:
            try:
                attendance_total += float(attendance)
                attendance_count += 1
            except ValueError:
                continue
    return round(attendance_total / attendance_count, 2) if attendance_count > 0 else 0

# ------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------
@app.route('/')
def index():
    fetch_all_student_data()
    return render_template_string('''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Student Portal — Dark Accent</title>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;600;700&display=swap" rel="stylesheet">
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css" />

  <style>
    :root{
      --bg: #0a090c;
      --panel: #0f0d13;
      --muted: #9aa0ac;
      --text: #e6eef8;
      --accent-a: #8b5cf6;
      --accent-b: #f59e0b;
      --accent-grad-start: #8b5cf6;
      --accent-grad-end: #f59e0b;
      --accent-grad: linear-gradient(135deg, var(--accent-grad-start) 0%, var(--accent-grad-end) 100%);
      --glass: rgba(255,255,255,0.02);
      --radius: 16px;
      --card-shadow: 0 10px 30px rgba(2,6,23,0.6);
      --glow: 0 8px 30px rgba(139,92,246,0.12);
    }

    *{box-sizing:border-box;margin:0;padding:0}
    html,body{
      height:100%;
      margin:0;
      padding:0;
      overflow-x:hidden;  /* prevent horizontal scroll */
    }
    body{
      font-family: 'Inter', ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial;
      background: linear-gradient(180deg, var(--bg), #09080a 60%);
      color:var(--text);
      -webkit-font-smoothing:antialiased;
      -moz-osx-font-smoothing:grayscale;
      padding:28px 16px;
      line-height:1.45;
    }

    .container{
      max-width:1200px;
      margin:0 auto;
      width:100%;
    }

    header{display:flex;align-items:center;gap:18px;margin-bottom:22px}
    .brand{display:flex;align-items:center;gap:12px;padding:10px 14px;border-radius:12px;background:linear-gradient(90deg, rgba(255,255,255,0.02), rgba(255,255,255,0.01));box-shadow:var(--card-shadow);border:1px solid rgba(255,255,255,0.03)}
    .brand i{background:var(--accent-grad);-webkit-background-clip:text;background-clip:text;color:transparent;font-size:20px}
    header h1{font-size:18px;font-weight:700;color:var(--text)}
    header p{color:var(--muted);font-size:13px}

    .dashboard{
      display:grid;
      grid-template-columns: minmax(0,320px) minmax(0,1fr);
      gap:24px;
      align-items:flex-start;
      width:100%;
    }

    /* Sidebar */
    .sidebar{
      background:linear-gradient(180deg, rgba(255,255,255,0.01), rgba(255,255,255,0.005));
      border-radius:18px;
      padding:18px;
      box-shadow:var(--card-shadow);
      border:1px solid rgba(255,255,255,0.03);
      max-width:100%;
    }
    .section-title{font-weight:600;color:var(--text);font-size:14px;display:flex;gap:10px;align-items:center;margin-bottom:12px}

    /* Custom dropdown */
    .custom-select{position:relative;margin-bottom:12px}
    .select-btn{
      width:100%;
      padding:12px 14px;
      border-radius:10px;
      border:1px solid rgba(255,255,255,0.04);
      background:linear-gradient(180deg, rgba(255,255,255,0.01), transparent);
      color:var(--text);
      display:flex;
      align-items:center;
      justify-content:space-between;
      cursor:pointer;
      font-size:14px;
    }
    .select-btn .label{display:flex;gap:10px;align-items:center}
    .select-btn .label i{background:var(--accent-grad);-webkit-background-clip:text;background-clip:text;color:transparent;border-radius:8px;padding:4px}
    .select-arrow{color:var(--muted);font-size:14px}

    /* Dropdown list panel */
    .select-list{
      position:absolute;
      left:0;
      right:0;
      top:calc(100% + 8px);

      /* SOLID glassy background so items behind don't bleed through */
      background: rgba(10, 9, 14, 0.98);
      backdrop-filter: blur(14px);

      border-radius:12px;
      padding:10px;
      box-shadow:var(--card-shadow);
      border:1px solid rgba(255,255,255,0.12);
      max-height:260px;
      overflow-y:auto;
      overflow-x:hidden;
      z-index:40;
      display:none;

      /* hide scrollbar inside dropdown */
      scrollbar-width:none;        /* Firefox */
    }
    .select-list::-webkit-scrollbar{
      width:0;
      height:0;                    /* Chrome / Edge / Safari */
    }


    .select-list .select-item{
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:10px;
      border-radius:10px;
      cursor:pointer;
      gap:10px;
      transition:all .12s ease;
    }
    .select-list .select-item:hover{transform:translateX(6px);box-shadow:var(--glow)}
    .select-list .select-item .meta{display:flex;flex-direction:column;min-width:0}
    .select-list .select-item .name{font-weight:700}
    .select-list .select-item .prn{font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

    .student-list{list-style:none;margin-top:14px;display:flex;flex-direction:column;gap:10px}
    .student-item{display:flex;justify-content:space-between;align-items:center;padding:12px;border-radius:12px;cursor:pointer;border:1px solid transparent;background:linear-gradient(180deg, rgba(255,255,255,0.01), transparent)}
    .student-item .student-info h3{font-size:14px;font-weight:700}
    .student-item .student-info p{font-size:12px;color:var(--muted)}
    .student-item:hover{box-shadow:var(--glow);transform:translateX(4px)}
    .student-item.active{background:linear-gradient(90deg, rgba(139,92,246,0.08), rgba(245,158,11,0.03));border:1px solid rgba(139,92,246,0.12)}

    /* Leaderboard */
    .leaderboard .leaderboard-item{
      display:flex;
      align-items:center;
      justify-content:space-between;
      gap:12px;
      padding:10px;
      border-radius:10px;
      background:transparent;
      border:1px solid rgba(255,255,255,0.02);
      margin-bottom:8px;
    }

    .leaderboard-left{
      display:flex;
      align-items:center;
      gap:12px;
      min-width:0;
      flex:1 1 auto;
    }
    .leaderboard-left .meta{
      display:flex;
      flex-direction:column;
      min-width:0;
      overflow:hidden;
    }
    .leaderboard-name{
      font-size:13px;
      font-weight:700;
      white-space:nowrap;
      text-overflow:ellipsis;
      overflow:hidden;
    }
    .leaderboard-prn{
      font-size:12px;
      color:var(--muted);
      white-space:nowrap;
      text-overflow:ellipsis;
      overflow:hidden;
    }

    .rank{
      min-width:36px;
      min-height:36px;
      border-radius:999px;
      background:linear-gradient(135deg,var(--accent-grad-start),var(--accent-grad-end));
      color:#08060a;
      display:flex;
      align-items:center;
      justify-content:center;
      font-weight:700;
      flex:0 0 auto;
    }

    .leaderboard-value{
      flex:0 0 auto;
      white-space:nowrap;
      font-weight:800;
      color:var(--accent-b);
      margin-left:12px;
    }

    /* Main content */
    .main-content{background:transparent;max-width:100%}
    .student-card{
      background:linear-gradient(180deg, rgba(255,255,255,0.01), rgba(255,255,255,0.005));
      border-radius:18px;
      padding:20px;
      box-shadow:var(--card-shadow);
      border:1px solid rgba(255,255,255,0.03);
      max-width:100%;
    }
    .student-header{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px}
    .student-name{font-size:20px;font-weight:800;letter-spacing:0.2px}
    .student-prn{font-size:13px;color:var(--muted)}

    .student-details{
      display:grid;
      grid-template-columns:repeat(3,1fr);
      gap:12px;
      margin-bottom:18px;
    }
    .detail-card{
      background:linear-gradient(180deg, rgba(255,255,255,0.01), rgba(255,255,255,0.005));
      padding:14px;
      border-radius:12px;
      text-align:left;
      border:1px solid rgba(255,255,255,0.02);
      backdrop-filter:blur(6px);
    }
    .detail-card .label{font-size:12px;color:var(--muted);margin-bottom:6px}
    .detail-card .value{font-weight:800;font-size:16px;color:var(--text)}

    /* Marks chart card */
    .marks-chart-card{
      margin-top:6px;
      margin-bottom:14px;
      padding:12px;
      border-radius:12px;
      background:linear-gradient(180deg, rgba(255,255,255,0.01), rgba(255,255,255,0.005));
      border:1px solid rgba(255,255,255,0.02);
      box-shadow: var(--card-shadow);
      max-width:100%;
    }
    .marks-chart-card h4{margin:0 0 8px 0;font-size:13px;color:var(--text);font-weight:700}

    .marks-chart-card .chart-wrap{
      height:360px;
      width:100%;
    }
    .marks-chart-card canvas{
      width:100% !important;
      height:100% !important;
      display:block;
    }

    .courses-container{margin-top:8px;max-width:100%}
    .course{
      border-radius:12px;
      overflow:hidden;
      border:1px solid rgba(255,255,255,0.02);
      margin-bottom:12px;
      background:linear-gradient(180deg, rgba(255,255,255,0.01), rgba(255,255,255,0.005));
    }
    .course-header{display:flex;justify-content:space-between;align-items:center;padding:12px 14px;cursor:pointer}
    .course-name{font-weight:700}
    .course-code{font-size:12px;color:var(--muted)}
    .course-content{padding:14px;border-top:1px solid rgba(255,255,255,0.02);display:none}

    .marks-grid{
      display:grid;
      grid-template-columns:repeat(auto-fit, minmax(120px,1fr));
      gap:10px;
    }
    .mark-item{
      padding:12px;
      border-radius:10px;
      border:1px solid rgba(255,255,255,0.02);
      text-align:left;
      background:linear-gradient(180deg, rgba(255,255,255,0.01), transparent);
    }
    .mark-label{font-size:12px;color:var(--muted)}
    .mark-value{font-weight:800;font-size:14px;color:var(--text)}

    .attendance{
      display:flex;
      align-items:center;
      gap:10px;
      padding:10px;
      border-radius:10px;
      margin-top:10px;
      border:1px solid rgba(255,255,255,0.02);
      background:linear-gradient(90deg, rgba(139,92,246,0.06), rgba(245,158,11,0.03));
    }
    .low-attendance{color:#ff6b6b;font-weight:700}

    /* Remove unknown right overlay if any */
    .page-right-overlay, .right-overlay, .side-overlay, .bg-strip,
    .purple-strip, .floating-strip, .right-glow, .page-glow{
      display:none !important;
    }
    *[style*="position:fixed"][style*="right"]{display:none !important;}
    *[style*="position:absolute"][style*="right"]{display:none !important;}
    body::before, body::after{display:none !important;background:none !important;content:none !important;}

    /* Responsive */
    @media (max-width:980px){
      body{padding:16px 10px;}
      .dashboard{grid-template-columns:1fr;}
      .student-details{grid-template-columns:repeat(2,1fr);}
      .marks-chart-card .chart-wrap{height:260px;}
    }
    @media (max-width:520px){
      header{flex-direction:column;align-items:flex-start}
      .student-details{grid-template-columns:1fr;}
      .marks-chart-card .chart-wrap{height:220px;}
    }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="brand"><i class="fas fa-graduation-cap"></i></div>
      <div>
        <h1>Student Portal</h1>
        <p>Dark, modern dashboard</p>
      </div>
    </header>

    <div class="dashboard">
      <aside class="sidebar">
        <div class="section-title"><i class="fas fa-users"></i>&nbsp; Students</div>

        <div class="custom-select">
          <div class="select-btn" id="selectBtn" onclick="toggleSelectList()">
            <div class="label"><i class="fas fa-user"></i><span id="selectLabel">Select a student...</span></div>
            <div class="select-arrow"><i class="fas fa-chevron-down"></i></div>
          </div>
          <div class="select-list" id="selectList" role="listbox"></div>
        </div>

        <ul class="student-list" id="studentList"></ul>

        <div style="margin-top:14px">
          <div class="section-title"><i class="fas fa-trophy"></i>&nbsp; Overall Performance</div>
          <div id="overallLeaderboard" class="leaderboard"></div>
        </div>

        <div style="margin-top:12px">
          <div class="section-title"><i class="fas fa-percentage"></i>&nbsp; Attendance</div>
          <div id="attendanceLeaderboard" class="leaderboard"></div>
        </div>
      </aside>

      <main class="main-content">
        <div id="studentDashboard">
          <div class="student-card">
            <div style="text-align:center;color:var(--muted)">Select a student on the left to view details</div>
          </div>
        </div>
      </main>
    </div>
  </div>

  <script>
    /* extra safeguard for random right-side strip */
    (function hideRightStrip(){
      function scanHide(){
        try{
          const all = Array.from(document.querySelectorAll('body *'));
          all.forEach(el=>{
            const r = el.getBoundingClientRect();
            if(r.width > 80 && r.height > 200 && Math.abs(window.innerWidth - r.right) <= 6){
              if(!el.closest('.container') && !el.closest('.dashboard')){
                el.style.display = 'none';
                el.dataset._hidden_by_patch = 'true';
              }
            }
          });
        }catch(e){}
      }
      scanHide(); setTimeout(scanHide,300); setTimeout(scanHide,1200);
    })();

    let studentsGlobal = [];
    let marksChartInstance = null;

    function toggleSelectList(){
      const el = document.getElementById('selectList');
      if(!el) return;
      el.style.display = el.style.display === 'block' ? 'none' : 'block';
    }
    document.addEventListener('click', (e)=>{
      const select = document.getElementById('selectList');
      const btn = document.getElementById('selectBtn');
      if(!select || !btn) return;
      if(!btn.contains(e.target) && !select.contains(e.target)){
        select.style.display = 'none';
      }
    });

    document.addEventListener('DOMContentLoaded', function() {
      fetch('/api/students')
        .then(r=>r.json())
        .then(students=>{
          studentsGlobal = students;
          const studentList = document.getElementById('studentList');
          const selectList = document.getElementById('selectList');
          const selectLabel = document.getElementById('selectLabel');

          studentList.innerHTML = '';
          selectList.innerHTML = '';

          students.forEach((student, idx)=>{
            const d = document.createElement('div');
            d.className = 'select-item';
            d.innerHTML = `
              <div class="meta">
                <div class="name">${student.name}</div>
                <div class="prn">${student.prn}</div>
              </div>`;
            d.addEventListener('click', ()=>{
              selectLabel.textContent = student.name + ' — ' + student.prn;
              selectList.style.display = 'none';
              document.querySelectorAll('.student-item').forEach(it=>it.classList.remove('active'));
              const target = document.querySelectorAll('.student-item')[idx];
              if(target) target.classList.add('active');
              loadStudentDetails(student.prn, student.name);
            });
            selectList.appendChild(d);

            const li = document.createElement('li');
            li.className = 'student-item';
            li.innerHTML = `
              <div class="student-info">
                <h3>${student.name}</h3>
                <p>${student.prn}</p>
              </div>
              <i class="fas fa-chevron-right" style="color:var(--muted)"></i>`;
            li.addEventListener('click', ()=>{
              document.querySelectorAll('.student-item').forEach(it=>it.classList.remove('active'));
              li.classList.add('active');
              selectLabel.textContent = student.name + ' — ' + student.prn;
              loadStudentDetails(student.prn, student.name);
            });
            studentList.appendChild(li);
          });
        });

      loadLeaderboards();
    });

    function buildMarksChart(detailed){
      const entries = Object.entries(detailed || {});
      if (!entries.length) return null;

      const courseLabels = entries.map(([_, d]) => d.course_name || 'Unknown');

      const examOrder = ['TH-ISE1','TH-ISE2','MSE','PR-ISE1','PR-ISE2','ESE'];
      const colors = {
        'TH-ISE1': '#8b5cf6',
        'TH-ISE2': '#f59e0b',
        'MSE':     '#ef476f',
        'PR-ISE1': '#06b6d4',
        'PR-ISE2': '#06d6a0',
        'ESE':     '#ffd166'
      };

      const lastIndex = examOrder.length - 1;

      const datasets = examOrder.map((exam, idx)=> {
        return {
          label: exam,
          data: entries.map(([_, d]) => {
            const v = d[exam];
            if (!v || v === 'N/A') return 0;
            const n = parseFloat(v);
            return isNaN(n) ? 0 : n;
          }),
          backgroundColor: colors[exam],

          // only the TOP layer of the stack gets rounded corners
          borderRadius: idx === lastIndex ? {topLeft: 8, topRight: 8} : 0,
          borderSkipped: idx === lastIndex ? false : 'top',

          barThickness: 28
        };
      });

      return { labels: courseLabels, datasets };
    }

    function renderMarksChartFromData(detailed){
      // Destroy old chart if present
      if (marksChartInstance){
        try { marksChartInstance.destroy(); } catch(e){}
        marksChartInstance = null;
      }

      const chartData = buildMarksChart(detailed);
      const canvas = document.getElementById('marksChart');
      if (!canvas || !chartData) return;

      const ctx = canvas.getContext('2d');

      // ✅ simple breakpoint
      const isMobile = window.innerWidth <= 600;

      marksChartInstance = new Chart(ctx, {
        type: 'bar',
        data: chartData,
        options: {
          responsive: true,
          maintainAspectRatio: false,
          layout: {
            padding: { bottom: 10 }
          },
          plugins: {
            legend: {
              labels: {
                color: '#e6eef8',
                boxWidth: 14,
                font: { size: 11 }
              }
            },
            tooltip: {
              backgroundColor: '#0b0b0d',
              titleColor: '#ffffff',
              bodyColor: '#ffffff'
            }
          },
          scales: {
            x: {
              stacked: true,
              ticks: {
                // ✅ hide labels completely on mobile
                display: !isMobile,
                color: '#9aa0ac',
                maxRotation: 0,
                minRotation: 0,
                autoSkip: false,
                font: { size: 10 },

                // ✅ desktop: wrap long labels into multiple lines
                callback: function(value){
                  if (isMobile) return '';   // just in case

                  const label = this.getLabelForValue(value);
                  const words = label.split(' ');
                  const lines = [];
                  let line = '';

                  words.forEach(w => {
                    if ((line + ' ' + w).length > 14) {
                      lines.push(line);
                      line = w;
                    } else {
                      line += (line ? ' ' : '') + w;
                    }
                  });
                  if (line) lines.push(line);
                  return lines;
                }
              },
              // ✅ hide vertical grid lines on mobile too
              grid: {
                color: 'rgba(255,255,255,0.03)',
                display: !isMobile
              }
            },
            y: {
              stacked: true,
              beginAtZero: true,
              ticks: {
                color: '#9aa0ac'
              },
              grid: { color:'rgba(255,255,255,0.03)' }
            }
          }
        }
      });
    }


    function loadStudentDetails(prn, name) {
      fetch(`/api/student_details/${prn}`)
        .then(r=>r.json())
        .then(data=>{
          if(data.error){
            document.getElementById('studentDashboard').innerHTML =
              '<div class="student-card"><div style="color:var(--muted);text-align:center">'
              + data.error + '</div></div>';
            return;
          }

          document.querySelectorAll('.student-item').forEach(item=>item.classList.remove('active'));
          document.querySelectorAll('.student-item').forEach(item=>{
            if(item.querySelector('h3').textContent===name) item.classList.add('active');
          });

          const detailed = data.data.detailed_marks || {};

          function calcOverall(dmarks){
            let total=0,count=0;
            for(const [s,e] of Object.entries(dmarks)){
              let st=0,sc=0;
              for(const [k,v] of Object.entries(e)){
                if(!['course_name','Attendance'].includes(k) && v && v!=='N/A'){
                  const n=parseFloat(v);
                  if(!isNaN(n)){ st+=n; sc++; }
                }
              }
              if(sc>0){ total+=st/sc; count++; }
            }
            return count ? (total/count).toFixed(2) : '0.00';
          }
          function calcAttendance(dmarks){
            let at=0,ac=0;
            for(const [s,e] of Object.entries(dmarks)){
              const a=e.Attendance;
              if(a && a!=='N/A'){
                const n=parseFloat(a);
                if(!isNaN(n)){ at+=n; ac++; }
              }
            }
            return ac ? (at/ac).toFixed(2) : '0.00';
          }

          let html = `
            <div class="student-card">
              <div class="student-header">
                <div>
                  <div class="student-name">${data.name}</div>
                  <div class="student-prn">${data.prn}</div>
                </div>
                <div style="text-align:right">
                  <div style="font-size:12px;color:var(--muted)">
                    ${data.data.student_info.course_info || 'N/A'}
                  </div>
                </div>
              </div>

              <div class="student-details">
                <div class="detail-card">
                  <div class="label">Overall Performance</div>
                  <div class="value">${calcOverall(detailed)}</div>
                </div>
                <div class="detail-card">
                  <div class="label">Avg. Attendance</div>
                  <div class="value">${calcAttendance(detailed)}%</div>
                </div>
                <div class="detail-card">
                  <div class="label">Last Sync</div>
                  <div class="value">${new Date().toLocaleString()}</div>
                </div>
              </div>

              <div class="marks-chart-card">
                <h4><i class="fas fa-chart-line"></i>&nbsp; Marks Overview</h4>
                <div class="chart-wrap">
                  <canvas id="marksChart"></canvas>
                </div>
              </div>

              <div class="courses-container">
                <h3 style="margin:8px 0 12px;font-size:14px;color:var(--text);font-weight:700">
                  <i class="fas fa-book"></i>&nbsp; Courses
                </h3>
          `;

          if(Object.keys(detailed).length>0){
            for(const [code,examData] of Object.entries(detailed)){
              const courseName = examData.course_name || code;
              const attendance = examData.Attendance || 'N/A';

              html += `
                <div class="course">
                  <div class="course-header" onclick="toggleCourse(this)">
                    <div>
                      <div class="course-name">${courseName}</div>
                      <div class="course-code">${code}</div>
                    </div>
                    <div class="toggle-icon"><i class="fas fa-chevron-down"></i></div>
                  </div>
                  <div class="course-content">
                    <div class="marks-grid">
                      <div class="mark-item"><div class="mark-label">MSE</div><div class="mark-value">${examData.MSE || 'N/A'}</div></div>
                      <div class="mark-item"><div class="mark-label">TH-ISE1</div><div class="mark-value">${examData['TH-ISE1'] || 'N/A'}</div></div>
                      <div class="mark-item"><div class="mark-label">TH-ISE2</div><div class="mark-value">${examData['TH-ISE2'] || 'N/A'}</div></div>
                      <div class="mark-item"><div class="mark-label">PR-ISE1</div><div class="mark-value">${examData['PR-ISE1'] || 'N/A'}</div></div>
                      <div class="mark-item"><div class="mark-label">PR-ISE2</div><div class="mark-value">${examData['PR-ISE2'] || 'N/A'}</div></div>
                      <div class="mark-item"><div class="mark-label">ESE</div><div class="mark-value">${examData.ESE || 'N/A'}</div></div>
                    </div>

                    <div class="attendance">
                      <i class="fas fa-calendar-check"></i>
                      <div style="font-size:13px">Attendance: <strong>${attendance}%</strong></div>
                      ${attendance !== 'N/A' && parseFloat(attendance) < 75
                        ? '<div class="low-attendance" style="margin-left:auto"><i class="fas fa-exclamation-triangle"></i>&nbsp;Low</div>'
                        : ''}
                    </div>
                  </div>
                </div>`;
            }
          } else {
            html += '<div style="padding:12px;color:var(--muted)">No course data available</div>';
          }

          html += '</div></div>';
          document.getElementById('studentDashboard').innerHTML = html;

          setTimeout(()=>{ renderMarksChartFromData(detailed); }, 60);
        })
        .catch(err=>{
          console.error(err);
          document.getElementById('studentDashboard').innerHTML =
            '<div class="student-card"><div style="color:var(--muted);text-align:center">Failed to load details</div></div>';
        });
    }

    function toggleCourse(element){
      const course = element.parentElement;
      const content = course.querySelector('.course-content');
      const icon = element.querySelector('.toggle-icon i');
      if(content.style.display==='block'){
        content.style.display='none';
        icon.className='fas fa-chevron-down';
      } else {
        content.style.display='block';
        icon.className='fas fa-chevron-up';
      }
    }

    function loadLeaderboards(){
      fetch('/api/overall_leaderboard')
        .then(r=>r.json())
        .then(data=>{
          const c=document.getElementById('overallLeaderboard');
          c.innerHTML='';
          data.slice(0,5).forEach((s,i)=>{
            const div=document.createElement('div');
            div.className='leaderboard-item';
            div.innerHTML = `
              <div class="leaderboard-left">
                <div class="rank">${i+1}</div>
                <div class="meta">
                  <div class="leaderboard-name">${s.name}</div>
                  <div class="leaderboard-prn">${s.prn}</div>
                </div>
              </div>
              <div class="leaderboard-value">${parseFloat(s.value).toFixed(2)}</div>`;
            c.appendChild(div);
          });
        });

      fetch('/api/attendance_leaderboard')
        .then(r=>r.json())
        .then(data=>{
          const c=document.getElementById('attendanceLeaderboard');
          c.innerHTML='';
          data.slice(0,5).forEach((s,i)=>{
            const div=document.createElement('div');
            div.className='leaderboard-item';
            div.innerHTML = `
              <div class="leaderboard-left">
                <div class="rank">${i+1}</div>
                <div class="meta">
                  <div class="leaderboard-name">${s.name}</div>
                  <div class="leaderboard-prn">${s.prn}</div>
                </div>
              </div>
              <div class="leaderboard-value">${parseFloat(s.value).toFixed(2)}%</div>`;
            c.appendChild(div);
          });
        });
    }
  </script>
</body>
</html>''')

@app.route('/api/fetch_data', methods=['POST'])
def fetch_student_data():
    data = request.get_json()
    prn = data.get('prn')
    dob = data.get('dob')

    if not prn or not dob:
        return jsonify({'message': 'PRN and DOB are required'}), 400

    try:
        client = CRCEPortalClient()
        success = client.login(prn, dob)
        if not success:
            return jsonify({'message': 'Failed to login to portal - check your credentials'}), 401

        data = client.get_dashboard_data()
        if data.get('status') == 'success':
            return jsonify(data), 200
        return jsonify({'message': 'Failed to fetch data from portal'}), 500
    except Exception as e:
        return jsonify({'message': f'Error fetching data: {str(e)}'}), 500

@app.route('/api/overall_leaderboard')
def overall_leaderboard():
    try:
        fetch_all_student_data()
        leaderboard_data = []
        for student in STUDENT_DATA:
            student_entry = student_cache.get(student['prn'])
            if student_entry and 'error' not in student_entry.get('data', {}):
                detailed_marks = student_entry['data'].get('detailed_marks', {})
                overall_performance = calculate_overall_performance(detailed_marks)
                leaderboard_data.append({
                    'name': student_entry['name'],
                    'prn': student_entry['prn'],
                    'value': overall_performance
                })
            else:
                leaderboard_data.append({
                    'name': student['name'],
                    'prn': student['prn'],
                    'value': 0
                })
        leaderboard_data.sort(key=lambda x: x['value'], reverse=True)
        return jsonify(leaderboard_data)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/attendance_leaderboard')
def attendance_leaderboard():
    try:
        fetch_all_student_data()
        leaderboard_data = []
        for student in STUDENT_DATA:
            student_entry = student_cache.get(student['prn'])
            if student_entry and 'error' not in student_entry.get('data', {}):
                detailed_marks = student_entry['data'].get('detailed_marks', {})
                avg_attendance = calculate_average_attendance(detailed_marks)
                leaderboard_data.append({
                    'name': student_entry['name'],
                    'prn': student_entry['prn'],
                    'value': avg_attendance
                })
            else:
                leaderboard_data.append({
                    'name': student['name'],
                    'prn': student['prn'],
                    'value': 0
                })
        leaderboard_data.sort(key=lambda x: x['value'], reverse=True)
        return jsonify(leaderboard_data)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/students')
def get_students():
    try:
        return jsonify(STUDENT_DATA)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/student_details/<prn>')
def get_student_details(prn):
    try:
        student_entry = student_cache.get(prn)
        if not student_entry:
            student_info = next((s for s in STUDENT_DATA if s['prn'] == prn), None)
            if not student_info:
                return jsonify({'error': 'Student not found'}), 404

            client = CRCEPortalClient()
            success = client.login(prn, student_info['dob'])
            if not success:
                return jsonify({'error': 'Failed to login for this student'}), 401

            data = client.get_dashboard_data()
            student_entry = {
                'name': student_info['name'],
                'prn': student_info['prn'],
                'data': data
            }
            student_cache[prn] = student_entry

        return jsonify(student_entry)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    import os
    port = int(os.environ.get('PORT', 502))
    app.run(debug=True, host='0.0.0.0', port=port)
