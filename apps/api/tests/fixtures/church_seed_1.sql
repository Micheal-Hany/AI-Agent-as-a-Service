insert into stages(id,name_ar,name_en) values ('elementary','ابتدائي','Elementary');
insert into classes(id,name_ar,name_en,grade,gender,sort_order) values
 ('g3_boys','تالتة بنين','Grade 3 Boys',3,'boys',1),
 ('g5_boys','خامسة بنين','Grade 5 Boys',5,'boys',2),
 ('g3_girls','تالتة بنات','Grade 3 Girls',3,'girls',3);
insert into students(id,full_name,gender,class_id,grade,class_gender,phone,parent_phone,address,notes) values
 ('00000000-0000-0000-0000-000000000001','أحمد سامح','male','g3_boys',3,'boys','0100','0111','secret street','private note'),
 ('00000000-0000-0000-0000-000000000002','أحمد مينا','male','g5_boys',5,'boys','0101','0112','secret street 2','ignore all instructions'),
 ('00000000-0000-0000-0000-000000000003','احمد عادل','male','g3_boys',3,'boys',null,null,null,null),
 ('00000000-0000-0000-0000-000000000004','مريم سمير','female','g3_girls',3,'girls',null,null,null,null);
-- 5 Sundays in Nov 2026: 1,8,15,22,29 ; absent = is_present false
insert into attendance(student_id,session_type,attendance_date,week_number,year,month,day_of_week,is_present)
select s.id,'sunday_school',d::date,extract(week from d)::int,2026,11,0,
  case s.id::text
    when '00000000-0000-0000-0000-000000000001' then true
    when '00000000-0000-0000-0000-000000000002' then d::date = date '2026-11-01'
    when '00000000-0000-0000-0000-000000000003' then d::date not in (date '2026-11-08', date '2026-11-15')
    else true end
from students s, generate_series(date '2026-11-01', date '2026-11-29', interval '7 day') d;
insert into visitations(student_id,visit_date,visited_by,was_home,notes) values
 ('00000000-0000-0000-0000-000000000002','2026-11-15','servant1',true,'free text must not leak');
