import re,json
import os; P=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+"/"
s=open(P+"src/base.html").read()
head=s[:s.index("<body>")]; body=s[s.index("<body>"):]
head=head.replace("footer{border-top",open(P+"src/visual.css").read()+"\nfooter{border-top",1)
def sec(i):
    m=re.search(r'<section class="band[^"]*" id="'+i+r'">.*?</div></section>\n', body, re.S); assert m,i; return m.group(0)
nav=body[body.index("<header>"):body.index("</header>")+9]
appx=body[body.index('<section class="band appx"'):body.index("<footer>")]
footer=body[body.index("<footer>"):body.index("<script>")]
script=body[body.index("<script>"):body.index("<script>window.__VD")]
V=json.load(open(P+"src/visual_data.json"))
vd={"flows":V["lp_flows"],"hist":V["lp_hist"],"funds":V["lp_funds"],"loan":V["loan"]}
data='<script>window.__VD='+json.dumps(vd).replace("</","<\\/")+';</script>\n'
new="<body>\n\n"+nav+"\n"+open(P+"src/story.html").read()+sec("explain")+open(P+"src/story2.html").read()+sec("outcomes")+sec("next")+appx+footer+script+data+"<script>\n"+open(P+"src/visual.js").read()+"\n</script>\n</body>\n</html>\n"
open(P+"index.html","w").write(head+new)
