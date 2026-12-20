"""Control commands are based on the final user transcript, never generated tool arguments."""
import re
import localization


MEETING = r'^(?:(?:好|好的|行|请|现在|那|我们|带我|帮我|给我|可以|一起|直接|你)*(?:(?:去|切换到|切到|转到|前往|进入|打开|进|到|在)?会议室(?:吧|去|演示|一下|开会|看看|讲解|聊|里|你|给我|汇报|工作|下)*|(?:去)?打开(?:一个|个)?会议窗口吧?)|(?:请|帮我|给我|我想|你)*(?:画|看看|展示|讲解|介绍|看|演示)(?:一下|下|个|一张)?(?:刚才的|这些|这个|这组|生成的|项目的|系统的)*(?:架构图|流程图|图片)吧?)$'


def localized_command(text, team):
    # Only full utterances become control commands, just as in the Chinese parser.
    def normalize(value):
        return re.sub(r"[\s，。？！、,.!?：:’']+", '', value).casefold()

    spoken = normalize(text)
    for key in ('确认派发', '取消派发', '会议室', '返回办公室', '项目进度', '团队进度', '回到 Lalo'):
        if spoken == normalize(localization.translate(key)):
            return key
    for key in 'ABC123':
        if spoken == normalize(localization.translate('选择{0}', key)):
            return '选择' + key
    for name in ['Lalo', *(member['name'] for member in team.values())]:
        if spoken == normalize(localization.translate('召见{0}', name)):
            return '召见' + name
    return text


def decide(text, actor, team):
    if localization.language.get() != 'zh':
        text = localized_command(text, team)
    s = re.sub(r'[\s，。？！、,.!?：:]+', '', text).casefold()
    names = {m['name'].casefold():a for a,m in team.items()}
    names.update({key:'lalo' for key in ('lalo','拉洛','拉落','拉罗','拉喽','拉鲁','项目经理')})
    for name, key in names.items():
        if actor == key and s.startswith(name) and s != name:
            s = s[len(name):]
            break
    choice = re.fullmatch(r'(?:我选|我选择|选择|选)([abc123一二三])', s)
    if choice:
        return {'action':'choice','key':dict(zip('123一二三','ABCABC')).get(choice[1],choice[1].upper())}
    if s in ('确认派发','确认派发任务','确认派发这个任务','确认发送任务'):
        return {'action':'confirm'}
    if re.search(r'^(?:请|你|我们|这次|这个任务|现在|我)*(?:先别|先不|暂时不|不要|不用|不需要|取消|不确认|别派|不派发)(?:再|现在)?(?:确认|发|派|做|执行|提交|给|实现|开发|修改|召唤|召见|切换|进入|去|叫|喊|任务|草稿|支持|$)|不要派发|取消派发',s):
        return {'action':'hold'}
    if re.search(r'^(?:请问|能否告诉我)|是否支持|支持了吗|支持吗|能不能查|怎么实现|如何实现|有没有实现|支持不支持',s):
        return None
    if (re.match(r'^(?:好|好的|行|请|现在|那|我们|带我|帮我|可以|一起|直接)*(?:去|切换到|切到|进入|到)会议室', s)
            and re.search(r'演示|展示|讲解|汇报|流程图|架构图|图片', s)
            and not re.search(r'派.{0,3}任务|布置|开发|修复|新增|支持|实现(?!了|过)|不要|不用|先别', s)):
        return {'action':'meeting'}
    if re.search(r'派(?:给你|个|一个|发一个|发个)?任务|布置(?:个|一个)?任务|(?:我们|咱们|系统|游戏端|需要|希望|我要|请|帮我|要)(?:也要|要|能|可以|能够)?支持|(?:帮我|给我|请你|你去|请|去|需要)(?:把.{0,30})?(?:实现|开发|增加|新增|修复|改成|改造)|^(?:实现|开发|修复|新增|添加).+', s):
        person = next((m['name'] for m in team.values() if actor=='lalo' and
                       re.search(r'(?:让|交给|派给|安排|叫|给)'+re.escape(m['name'].casefold()),s)), '')
        return {'action':'draft','instruction':text,'employee':person}
    if re.fullmatch(MEETING,s):
        return {'action':'meeting'}
    if re.fullmatch(r'(?:请|带我|我们)?(?:返回|回到|回|切回|退出|离开)(?:办公室|会议室)吧?',s):
        return {'action':'office'}
    if re.search(r'项目(?:管理)?进度|项目汇报|团队(?:进度|进展|汇报|工作情况)|(?:大家|每个员工|所有员工|全员|每个人|员工们).{0,14}(?:做什么|做啥|干嘛|干什么|忙什么|进度|工作|任务|进展)|(?:汇报|展示|看看|看下|听听).{0,8}(?:项目|团队)(?:的)?(?:进展|情况|进度)|^项目进展',s):
        return {'action':'project'}
    for name,key in sorted(names.items(),key=lambda pair:-len(pair[0])):
        if re.fullmatch(r'(?:请|帮我|给我|麻烦|现在|把|让|召唤|召见|叫|喊|找|叫来|请来|切换到|回到|返回)*'+
                        re.escape(name)+r'(?:来|回来|过来|叫过来|喊过来|叫来|喊来|一下|汇报工作|汇报|吧|见我|找我|来找我|去办公室)*',s):
            return {'action':'visit','actor':key}
    return None
