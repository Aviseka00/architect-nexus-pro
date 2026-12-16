import math
from datetime import date,timedelta
def study(s, start, durations, occupants, watts, voltage, pf, water, cooling):
    rooms=[r for r in s["rooms"] if r["name"] not in ("Courtyard","Terrace")]
    area=sum(r["w"]*r["d"]*.3048**2 for r in rooms)
    schedule=[]; day=date.fromisoformat(start)
    for name,duration in zip(["Site preparation","Foundations","Frame","Envelope","Services","Finishes"],durations):
        end=day+timedelta(days=duration)
        schedule.append(dict(task=name,start=day.isoformat(),finish_exclusive=end.isoformat(),days=duration))
        day=end
    return dict(area_m2=round(area,2),electrical_connected_kW=round(area*watts/1000,3),single_phase_current_A=round(area*watts/(voltage*pf),3),water_L_day=occupants*water,cooling_screening_kW=round(area*cooling/1000,3),schedule=schedule,note="User-assumed demand densities and sequential calendar durations only. No circuit, pipe, HVAC, fire or code sizing.")
def elevation(s):
    import html
    scale=8
    width=s["width"]*scale+80
    height=s["floors"]*11*scale+80
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}"><rect width="100%" height="100%" fill="white"/>']
    for l in range(s["floors"]):
        y=height-40-(l+1)*11*scale
        for r in s["rooms"]:
            if r["level"]!=l or r["name"] in ("Courtyard","Terrace"):continue
            x=40+r["x"]*scale;w=r["w"]*scale
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{11*scale}" fill="none" stroke="#334155"/>')
        parts.append(f'<text x="4" y="{y+15}" font-size="10">L{l}</text>')
    parts.append('<text x="40" y="20" font-size="12">Concept projected room envelopes — not facade construction drawing</text></svg>')
    return ''.join(parts)
