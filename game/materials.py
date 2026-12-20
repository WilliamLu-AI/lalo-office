"""Actor-scoped, in-memory presentation jobs. Only referenced local images are served."""
import asyncio
import re
import secrets
from pathlib import Path
from typing import Literal

from localization import translate as t, prompt
from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from presenter.material_agent import Document, Page, compose
from presenter.providers import Providers
from presenter.settings import Settings

GALLERY = [["三国演义 · 鲁肃复命，江边验箭","从周瑜的视角看，鲁肃复命，江边验箭。第四十六回。鲁肃回报取箭经过，手中验箭和岸边搬运合入同一画面。"],["水浒传 · 段景住报失照夜玉狮子","从晁盖的视角看，段景住报失照夜玉狮子。第六十回。曾头市夺马，聚义厅听报。以套色木刻表现人物的火气。"],["西游记 · 花果山群猴告急","从孙悟空的视角看，花果山群猴告急。第二回。悟空学艺归来，群猴诉说混世魔王掳走子侄。此时尚未取得金箍棒。"],["红楼梦 · 管事呈交旧账","从探春的视角看，管事呈交旧账。第五十五回。将理家查例、取账和众人反应合为一幕。"],["百年孤独 · 马孔多的糖果作坊交货","从乌尔苏拉的视角看，马孔多的糖果作坊交货。取材于布恩迪亚家的糖果和烘焙生意。呈样与动物投影是画面构想。"],["加勒比海盗 · 吉布斯在码头介绍新船员","从杰克船长的视角看，吉布斯在码头介绍新船员。取材于托尔图加招募船员的桥段，船员群像重新设计。"],["华尔街之狼 · 销售主管递上成交单","从乔丹·贝尔福特的视角看，销售主管递上成交单。以电影中的长岛券商办公室为背景，报单瞬间为创作。"],["古希腊 · 菲狄亚斯呈报卫城工程","从伯里克利的视角看，菲狄亚斯呈报卫城工程。依据普鲁塔克关于工程主持者的记述，现场看浮雕为推想。"],["拿破仑 · 苏尔特指向普拉岑高地","从拿破仑的视角看，苏尔特指向普拉岑高地。1805 年奥斯特里茨战役。根据战况重构会报瞬间。"],["叶卡捷琳娜大帝 · 冬宫验收新藏画","从叶卡捷琳娜二世的视角看，冬宫验收新藏画。以 1764 年购入的画藏为据，冬景画、人物和开箱过程为推想。"],["西西弗斯 · 赫尔墨斯回报巨石再度上山","从哈迪斯的视角看，赫尔墨斯回报巨石再度上山。借黑绘陶瓶中四位人物的关系设计，回报情节为神话改编。"]]
ROOT = Path(__file__).resolve().parent/'gallery'


class Brief(BaseModel):
    actor: str
    target: str = ''
    mode: Literal['auto','work','flow','images','gallery'] = 'auto'
    topic: str = Field(default='', max_length=1200)
    evidence: str = Field(default='', max_length=12000)


def local_images(text, root, assets):
    pages = []
    if not root:
        return pages
    base = Path(root).resolve()
    for match in re.finditer(r'!?\[([^\]\n]*)\]\(<?([^<>\n]+?\.(?:png|jpe?g|webp))>?\)([^\n]*)', text, re.I):
        label, raw, caption = match.groups()
        if raw.startswith(('//','\\\\')) or '://' in raw or '..' in Path(raw).parts:
            continue
        path = Path(raw)
        if path.is_absolute() and not path.is_relative_to(base):
            continue
        try:
            path = (base/path).resolve()
            if not path.is_relative_to(base) or not path.is_file() or path.stat().st_size > 25000000:
                continue
        except (ValueError,OSError):
            continue
        key = f'image{len(pages)}'
        assets[key] = (base,path)
        heading = (label.strip() or path.stem)[:100]
        pages.append(Page(kind='image',asset=key,title=heading,note=(caption.strip(' ：:，。-') or heading)[:600]))
        if len(pages)==36:
            break
    return pages


def install_materials(router, roster, report, project, state):
    jobs, tasks = {}, set()

    def check(b):
        if b.actor=='lalo' and not b.target:
            return
        if not b.target or roster().get(b.actor,{}).get('target')!=b.target:
            raise HTTPException(409,t('员工绑定已改变，请重新进入会议室。'))

    async def generate(b, job, assets):
        mode = b.mode
        if mode=='auto':
            if re.search('图片|原画|插画|这些图|这组图',b.topic):
                mode='images'
            elif re.search('架构图|流程图|→|->|=>',b.topic):
                mode='flow'
        if mode=='gallery' or mode=='images' and re.search('十一张|11张|文学与历史',b.topic):
            pages=[]
            for i,(title,note) in enumerate(GALLERY,1):
                assets[str(i)]=(ROOT,ROOT/f'{i:02}.png')
                pages.append(Page(kind='image',title=t(title),note=t(note),asset=str(i)))
            return Document(title=t('十一种汇报场景'),pages=pages,source=t('场景原画库'))
        evidence=b.evidence
        source=t('指定材料')
        if not evidence and not re.search('→|->|=>',b.topic):
            if b.actor=='lalo':
                rows=(await project())['rows']
                source=t('团队进度')
                evidence='\n'.join(f"{r['name']} · {r['status']} {r['task']} {r['result']} {' '.join(r['pending'])}" for r in rows)
            else:
                result=await report(b.actor)
                if result['target']!=b.target:
                    raise HTTPException(409)
                evidence=result['text']
                source=t('员工最近汇报')
        check(b)
        job['status']='writing'
        if mode in ('auto','images') and b.target and '](' in evidence:
            agent=next((a for a in (await state())['agents'] if a['id']==b.target),{})
            images=await asyncio.to_thread(local_images,evidence,agent.get('worktree_path') or agent.get('repo_path'),assets)
            if images:
                return Document(title=t('任务图片讲解'),source=source,pages=images)
        if mode=='images':
            raise ValueError(t('未找到任务图片。可选择下方的十一幅原画，或在员工汇报中附上项目内的 Markdown 图片和说明。'))
        if not evidence and mode!='flow' and not re.search('→|->|=>',b.topic):
            raise ValueError(t('暂无工作记录。可以输入汇报内容，或选择原画和流程图。'))
        settings=Settings()
        provider=Providers(settings) if settings.get('OPENAI_API_KEY') else None
        try:
            return await compose(b.topic,evidence,mode,source,provider,translate=t,localize_prompt=prompt)
        finally:
            if provider:
                await provider.close()

    async def run(b,job,assets):
        try:
            doc=await asyncio.wait_for(generate(b,job,assets),90)
            check(b)
            job.update(status='ready',document=doc.model_dump())
        except ValueError as exc:
            job.update(status='failed',error=str(exc) if type(exc) is ValueError else t('材料格式无效，请调整后重试。'))
        except Exception:
            job.update(status='failed',error=t('无法取得汇报材料，请检查员工绑定或稍后重试。'))

    @router.post('/materials')
    async def start_materials(b:Brief):
        check(b)
        if len(tasks)>=6:
            raise HTTPException(429,t('正在备稿，请稍后重试。'))
        while len(jobs)>=32:
            del jobs[next(k for k,(_,j,_) in jobs.items() if j['status'] in ('ready','failed'))]
        key=secrets.token_hex(12)
        job={'id':key,'status':'collecting'}
        assets={}
        jobs[key]=(b,job,assets)
        task=asyncio.create_task(run(b,job,assets))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return job.copy()

    def lookup(key):
        if key not in jobs:
            raise HTTPException(404,t('材料已过期，请重新生成。'))
        b,job,assets=jobs[key]
        check(b)
        return job,assets

    @router.get('/materials/{key}')
    async def status(key:str):
        return lookup(key)[0]

    @router.get('/materials/{key}/assets/{asset}')
    def image(key:str,asset:str):
        job,assets=lookup(key)
        if job['status']!='ready' or asset not in assets:
            raise HTTPException(404)
        root,path=assets[asset]
        if not path.resolve().is_relative_to(root) or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path,headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
