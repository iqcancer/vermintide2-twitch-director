"""Pure calculations shared by the decision engine, Mod endpoint and simulator."""
from math import isfinite

DANGERS = ('splitting_enemies','darkness','leash','ticking_bomb','bloodlust')
SLOTS = ('healthkit','potion','grenade')
STATUS = dict(dead='死亡', downed='倒地', disabled='被控', wounded='黑白血')


def ratio(value, default=0):
    if value is None:
        return default
    if type(value) not in (int,float) or not isfinite(value) or not 0 <= value <= 1:
        raise ValueError('ratio')
    return value


def pacing(value):
    """Native pacing is in percent and may overshoot. Keep normalized snapshots idempotent."""
    if value is None:
        return 0
    if type(value) not in (int,float) or not 0<=value<=1000:
        raise ValueError('pacing_intensity')
    return min(1,value/100) if value>1 else value


def count(value):
    if isinstance(value, (list,dict)):
        return len(value)
    if type(value) not in (int,float,bool) or not 0 <= value <= 100000:
        raise ValueError('count')
    return int(value)


def names(values):
    if isinstance(values,dict):
        values = [k for k,v in values.items() if v]
    if not isinstance(values,list) or len(values)>64:
        raise ValueError('list')
    return [str(v.get('name') or v.get('id') or '')[:80] if isinstance(v,dict)
            else str(v)[:80] for v in values]


def normalize_player(p):
    slots = p.get('slots') or p.get('items') or p.get('inventory') or {}
    pid = p.get('player_id',p.get('id'))
    if not isinstance(slots,dict) or type(pid) not in (str,int) or not 1 <= len(str(pid).strip()) <= 96:
        raise ValueError('player_id/slots')
    profile = p.get('profile_index')
    if profile is not None and (type(profile)!=int or not 1<=profile<=16):
        raise ValueError('profile_index')
    result = dict(player_id=str(pid),name=str(p.get('name') or p.get('player_name') or pid)[:64],
                  profile_index=profile,perm_hp_ratio=ratio(p.get('perm_hp_ratio',p.get('hp_ratio')),1),
                  temp_hp_ratio=ratio(p.get('temp_hp_ratio')),ammo_ratio=ratio(p.get('ammo_ratio'),None),
                  buffs=names(p.get('buffs') or p.get('active_buffs') or []),slots={})
    coins = p.get('coins',p.get('soft_currency'))
    if coins is not None:
        if type(coins)!=int or not 0<=coins<=2**63-1:
            raise ValueError('coins')
        result['coins'] = coins
    for key in SLOTS:
        value = slots.get(key,slots.get('slot_'+key,p.get(key,p.get('slot_'+key))))
        result['slots'][key] = str(value)[:64] if value and value not in ('none','empty') else ''
    result['has_tome'] = bool(p.get('has_tome') or p.get('tome') or p.get('carrying_tome')
                              or 'tome' in result['slots']['healthkit'].lower())
    result['has_grimoire'] = bool(p.get('has_grimoire') or p.get('grimoire') or p.get('carrying_grimoire')
                                  or 'grim' in result['slots']['potion'].lower())
    for key in (*STATUS,'surrounded'):
        result[key] = bool(p.get(key))
    if p.get('alive') is False:
        result['dead'] = True
    for key in ('career','role','hero'):
        if key in p:
            result[key] = str(p[key])[:60]
    return result


def snapshot(state):
    """Whitelist game data before caching, rendering or sending it to a model."""
    m,c,players = state.get('map',{}),state.get('combat',{}),state.get('players',[])
    if not isinstance(m,dict) or not isinstance(c,dict) or not isinstance(players,list) or len(players)>16:
        raise ValueError('map/combat/players')
    team = [normalize_player(p) for p in players]
    if len({p['player_id'] for p in team})!=len(team):
        raise ValueError('duplicate player_id')
    level = dict(name=str(m.get('display_name') or m.get('name') or m.get('map_name') or m.get('level_key') or m.get('level_id') or '未知地图')[:96],
                 in_keep=bool(m.get('in_keep') or state.get('in_keep')),
                 difficulty=str(m.get('difficulty') or m.get('difficulty_name') or '未知难度')[:64],
                 progress=ratio(m.get('progress')),grimoires=count(m.get('grimoires',sum(p['has_grimoire'] for p in team))),
                 tomes=count(m.get('tomes',sum(p['has_tome'] for p in team))))
    if 'is_deus' in m:
        level['is_deus']=bool(m['is_deus'])
    for key in ('level_id','level_key','game_mode','mode','theme','curse'):
        if key in m:
            level[key] = str(m[key])[:80]
    bosses = c.get('alive_bosses',0)
    combat = dict(alive_bosses=names(bosses) if isinstance(bosses,list) else count(bosses),
                  has_horde=bool(c.get('has_horde')),alive_specials_count=count(c.get('alive_specials_count',0)),
                  pacing_intensity=pacing(c.get('pacing_intensity')),
                  boss_event_running=bool(c.get('boss_event_running') or m.get('boss_event_running')),
                  active_mutators=names(c.get('active_mutators') or c.get('mutators') or state.get('active_mutators')
                                        or state.get('mutators') or []))
    return dict(map=level,combat=combat,players=team)


def hp_stats(team):
    return {'bars':[dict(ratio=min(1,p['perm_hp_ratio']+.45*p['temp_hp_ratio']),
                         down=p['downed'] or p['dead'] or p['disabled']) for p in team]}


def hp_summary(team):
    parts = []
    for p in team:
        status = ' '.join(v for k,v in STATUS.items() if p[k])
        parts.append(f"{p['name']} 绿{p['perm_hp_ratio']:.0%} 白{p['temp_hp_ratio']:.0%} {status}".strip())
    return ' | '.join(parts)


def hazard(p):
    return 1-min(1,p['perm_hp_ratio']+.45*p['temp_hp_ratio']) + (
        .85*p['dead']+.65*p['downed']+.5*p['disabled']+.4*p['wounded']+.2*p['surrounded'])


def free(p,slot):
    return not (p['slots'][slot] or slot=='healthkit' and p['has_tome'] or slot=='potion' and p['has_grimoire'])


# These weights are utility for the team, not native spawn costs. Danger
# scales with pressure, while guaranteed rewards keep their positive sign.
CURSES = {
    'curse_corrupted_flesh': ('纳垢·腐化血肉', 2.4),
    'curse_rotten_miasma': ('纳垢·腐败瘴气', 2.7),
    'curse_skulking_sorcerer': ('纳垢·潜伏巫师', 2.1),
    'curse_change_of_tzeentch': ('奸奇·异变', 2.5),
    'curse_bolt_of_change': ('奸奇·变异魔箭', 2.2),
    'curse_egg_of_tzeentch': ('奸奇·魔卵', 2.6),
    'curse_skulls_of_fury': ('恐虐·狂怒骷髅', 2.0),
    'curse_khorne_champions': ('恐虐·冠军勇士', 2.8),
    'curse_blood_storm': ('恐虐·血风暴', 2.6),
    'curse_greed_pinata': ('色孽·贪婪（+硬币）', .7),
    'curse_empathy': ('色孽·伤害分摊', 2.4),
    'curse_abundance_of_life': ('色孽·回血球', .1),
    'curse_shadow_homing_skulls': ('比拉克·追踪骷髅', 2.3),
    'curse_belakor_totems': ('比拉克·图腾', 2.7),
}
MODIFIERS = {
    'increased_deus_soft_currency': ('+硬币', .8),
    'increased_healing': ('+医疗', .8),
    'increased_deus_potions': ('+药水', .5),
    'increased_grenades': ('+炸弹', .6),
    'increased_ammo': ('+弹药', .5),
}
for _enemy, _label, _weight in [('monsters','Boss',1.5),('specials','特感',1.2),
                                ('elites','精英',1.),('hordes','鼠潮',.8),('roamers','游荡',.4)]:
    MODIFIERS['deus_less_'+_enemy] = ('-'+_label, _weight)
    MODIFIERS['deus_more_'+_enemy] = ('+'+_label, -_weight)

BOONS = {
    'attack_speed': ('攻速',1.6), 'crit_chance': ('暴击率',1.3),
    'ability_cooldown_reduction': ('技能冷却缩减',1.7), 'health': ('生命上限',1.5),
    'crit_boost': ('暴击伤害',1.), 'power_vs_large': ('对大型敌人威力',1.1),
    'movespeed': ('移速',.9), 'stamina': ('耐力',1.2), 'block_cost': ('格挡消耗降低',1.3),
    'fatigue_regen': ('耐力恢复',1.2), 'push_block_arc': ('推挡角度',.7),
}
SHRINES = {'shop_harmony':'和谐神龛','shop_strife':'纷争神龛','shop_fortune':'财富神龛'}


def average_coins(team):
    balances = [p['coins'] for p in team if p.get('coins') is not None]
    return sum(balances)/len(balances) if balances else None


def evaluate_deus_node(node, scene):
    if not isinstance(node,dict) or not node:
        return 0., '节点信息缺失'

    def key(k):
        value = str(node.get(k) or '').strip().lower()
        return '' if value in ('none','false','no_curse','无','无诅咒') else value

    pressure = scene.pressure
    danger = 1 + .8*pressure
    need = 1-scene.green + .5*sum(free(p,'healthkit') for p in scene.team)/scene.n
    score, parts = 0., []
    level,shop,base = key('level_type'),key('shop_type'),key('base_level')
    fields = ' '.join([level,key('node_type'),key('theme'),shop])
    if shop or base in SHRINES or any(s in fields for s in ('shop','shrine','sanctuary','神龛','商店')):
        shrine = shop if shop in SHRINES else base
        coins = scene.coins
        # Unknown balance is distinct from an empty purse.
        buying = .5 if coins is None else min(1,coins/300)
        score += .9 + 2.8*buying + pressure
        parts.append(SHRINES.get(shrine,'神龛/商店'))
        if shrine=='shop_harmony':
            score += need*(1.4+buying) + scene.wounds/scene.n
            parts.append('治疗续航')
        elif shrine=='shop_strife':
            score += .6 + .5*buying + .4*sum(free(p,'grenade') for p in scene.team)/scene.n
            parts.append('输出与炸弹')
        elif shrine=='shop_fortune':
            score += .4 + .9*buying
            parts.append('拉纳德赐福')
    else:
        if level=='travel':
            score += .3
            parts.append('旅途')
        elif level=='signature':
            score -= .35*danger
            parts.append('特色关')
        elif any(s in fields for s in ('arena','citadel','final','boss')):
            score -= 1.2*danger
            parts.append('竞技场')
        conflict = key('conflict_settings')
        if 'beastmen' in conflict:
            score -= .65*danger
            parts.append('野兽人')
        elif conflict=='deus_skaven_chaos':
            parts.append('鼠人/混沌')

    curse = key('curse')
    if curse:
        fallback = 2.5 if any(s in curse for s in ('blood','lightning','explos','decay','danger','deadly','nurgle','khorne')) else 1.3
        label,risk = CURSES.get(curse,('诅咒 '+curse[:32],fallback))
        if curse=='curse_empathy' and scene.n>4:
            risk += 3 + .4*(scene.n-4)
            label += f'（{scene.n}人高危）'
        elif curse=='curse_abundance_of_life':
            score += 2*(1-scene.green)
        elif curse=='curse_greed_pinata':
            score += .5
        parts.append(label)
        score -= risk*danger
    elif not shop and base not in SHRINES:
        parts.append('无诅咒')

    mods = node.get('minor_modifier_group')
    if isinstance(mods,str):
        mods = mods.split(',')
    labels = []
    if isinstance(mods,list):
        for mod in dict.fromkeys(x.lower().strip() for x in mods if isinstance(x,str) and x.strip()):
            label,delta = MODIFIERS.get(mod,(mod[:24],0))
            labels.append(label)
            score += delta*danger if delta<0 else delta
            if mod=='increased_healing':
                score += need
    if labels:
        parts.append('/'.join(labels))

    rewards = []
    boon = key('terror_event_power_up')
    if boon:
        label,value = BOONS.get(boon,('赐福' if boon=='true' else boon[:24],.7))
        score += value
        rewards.append(label)
    count = node.get('grant_random_power_up_count')
    if type(count) in (int,float) and 1<=count<=100:
        score += int(count)*.9
        rewards.append(f'随机赐福×{int(count)}')
    if rewards:
        rarity = key('terror_event_power_up_rarity')
        score += {'rare':.15,'exotic':.3,'unique':.45}.get(rarity,0)
        parts.append('奖励：'+'/'.join(rewards))
    if node.get('leads_to_shop') is True:
        score += .7 + .4*pressure
        parts.append('下站可进神龛')
    return round(score,3), ' · '.join(parts)


class Battle:
    def __init__(self,state):
        self.state = snapshot(state)
        self.level,self.combat,self.team = (self.state[k] for k in ('map','combat','players'))
        m,c,team = self.level,self.combat,self.team
        self.n = max(1,len(team))
        self.coins = average_coins(team)
        self.down = sum(p['dead'] or p['downed'] for p in team)
        self.bosses = count(c['alive_bosses'])
        self.danger = sum(any(key in a.lower() for key in DANGERS) for a in c['active_mutators'])
        self.green = sum(p['perm_hp_ratio'] for p in team)/self.n if team else 1
        self.wounds = sum(p['wounded'] for p in team)
        self.pressure = min(1, .74*sum(map(hazard,team))/self.n + min(.4,.27*self.bosses)
            + .14*c['has_horde'] + min(.18,.035*c['alive_specials_count']) + .12*c['pacing_intensity']
            + min(.24,.12*self.danger) + .08*(m['progress']>=.78) + .13*c['boss_event_running']
            + .07*(m['grimoires']>=1))

    def summary(self):
        c,m = self.combat,self.level
        risks = [f"Boss {self.bosses}",f"特感 {c['alive_specials_count']}"]
        if self.coins is not None:
            risks.append(f'人均硬币 {self.coins:.0f}')
        for flag,label in ((c['has_horde'],'鼠潮'),(c['boss_event_running'],'首领战'),
                           (self.danger,'高危突变'),(self.down,f'倒地/死亡 {self.down}'),
                           (self.wounds,f'黑白血 {self.wounds}'),(m['grimoires'],f"红书 {m['grimoires']}")):
            if flag:
                risks.append(label)
        return f"{m['name']} {m['progress']:.0%} · 平均绿血 {self.green:.0%} · "+'、'.join(risks)+f" · 压力 {self.pressure:.0%}"

    def utility(self,o):
        score,cat = o.score,o.category
        notes = []
        if cat=='deus_level':
            delta,summary = evaluate_deus_node(o.deus_node,self)
            return score+delta,summary
        if cat in ('boss','elite') and (self.bosses or self.down>=2 or self.combat['boss_event_running']):
            score -= 5
            notes.append('增援叠加风险')
        if cat=='mutator' and self.danger:
            score -= 4
            notes.append('突变叠加')
        if cat in ('heal','item_med') and self.team:
            empty = sum(free(p,'healthkit') for p in self.team)
            score += 5*(1-self.green)+3*self.wounds/self.n+2*empty/self.n
            if self.green>=.94 and not self.wounds and not empty:
                score -= 4
            notes.append(f'空医疗格 {empty}/{self.n}')
        if o.slot_hint=='ammo':
            ammo = [p['ammo_ratio'] for p in self.team if p['ammo_ratio'] is not None]
            if ammo:
                avg = sum(ammo)/len(ammo)
                score += 4*(.5-avg)
                notes.append(f'弹药 {avg:.0%}')
        if o.slot_hint in SLOTS and self.team:
            empty = sum(free(p,o.slot_hint) for p in self.team)
            if o.slot_hint!='healthkit':
                score += 2*empty/self.n if empty else -3
                notes.append(f"空{'药水' if o.slot_hint=='potion' else '炸弹'}格 {empty}/{self.n}")
            book = {'potion':'has_grimoire','healthkit':'has_tome'}.get(o.slot_hint)
            if book and all(p[book] for p in self.team):
                score -= 5
                notes.append('避免顶书')
        if o.template_id and any(o.template_id in p['buffs'] for p in self.team):
            score -= 2 if o.score>0 else 1
            notes.append('已有同类效果')
        return score,'，'.join(notes)

    def candidates(self,tags):
        eligible = [p for p in self.team if hero_tag(p) in tags]
        return [p for p in eligible if not (p['dead'] or p['downed'])] or eligible

    def rank(self,players,event,personality,rng):
        ranked = list(players)
        rng.shuffle(ranked)
        if personality=='chaos':
            return ranked
        good = event.score>=0
        def need(p):
            score = hazard(p)+.35*p['has_grimoire']
            if good:
                if event.slot_hint in SLOTS:
                    score += 2*free(p,event.slot_hint)
                    if (event.slot_hint=='healthkit' and p['has_tome']) or (event.slot_hint=='potion' and p['has_grimoire']):
                        score -= 5
                score += .6*(1-p['perm_hp_ratio'])
                if event.template_id and event.template_id in p['buffs']:
                    score -= 2
            else:
                score -= .2*(p.get('role') in ('frontline','tank'))
                if personality=='mischievous' and self.pressure<.45:
                    score += rng.random()*.3
            return score
        return sorted(ranked,key=need,reverse=good != (personality=='cruel'))


def hero_tag(player):
    i = player['profile_index']
    return '#'+chr(64+i) if i and 1<=i<=5 else None
