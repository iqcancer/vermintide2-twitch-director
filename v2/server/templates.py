"""Native Twitch template IDs are stable across HUD languages. No state.json rows."""
DEUS_PREFIX = 'twitch_vote_deus_select_level_'
TEMPLATES = {}


def _add(key, zh, en, effect, category, cost, score, multi=False, slot=''):
    TEMPLATES['twitch_'+key] = dict(zh_name=zh, en_name=en, effect_zh=effect,
        category=category, native_cost=cost, default_score=score, multiple_choice=multi, slot_hint=slot)


_add('add_speed_potion_buff','速度祝福','Boon of Speed','全队加速','buff',-200,3)
_add('add_damage_potion_buff','力量祝福','Boon of Strength','提高全队伤害','buff',-200,3)
_add('add_cooldown_potion_buff','专注祝福','Boon of Concentration','加快全队技能恢复','buff',-200,3)
_add('grimoire_health_debuff','鼠之诅咒','Curse of the Rat','降低全队生命上限','debuff',200,-3)
_add('no_overcharge_no_ammo_reloads','火力全开','Guns Blazing','暂时免过热和弹药消耗','buff',-200,3,False,'ammo')
_add('health_regen','再生祝福','Blessing of Regeneration','全队持续恢复永久血量','heal',-200,4)
_add('health_degen','生命损失','Blood Loss','目标持续受到伤害','debuff',100,-3,True)
_add('vote_activate_root_all','群体缠绕荆棘','Massed Tangling Thorns','限制全队移动和闪避','debuff',200,-3)
_add('vote_activate_root','缠绕荆棘','Tangling Thorn','限制目标移动和闪避','debuff',100,-2,True)
_add('vote_hemmoraghe','失血','Curse of Anraheir','目标移动时大量失血','debuff',200,-3,True)
_add('vote_full_temp_hp','大地之血','Earth Blood','全队补满临时生命并清除伤势','heal',-200,4)
_add('vote_critical_strikes','恐惧野蛮巨兽','Savage Beast of Horrors','全队20秒必定暴击','buff',-200,3)
_add('vote_infinite_bombs','无限破片',"Fozzrik's Fantastic Fulminate",'目标暂时获得无限破片手雷','buff',-200,3,True,'grenade')
_add('vote_invincibility','闪耀长袍','Glittering Robe','暂时保护目标免于死亡','heal',-200,4,True)

for key, zh, en, slot, score in [
    ('first_aid_kit','医疗用品','Medical Supplies','healthkit',4),
    ('healing_draught','治疗药水','Healing Draught','healthkit',4),
    ('damage_boost_potion','力量药水','Potion of Strength','potion',2),
    ('speed_boost_potion','速度药水','Potion of Speed','potion',2),
    ('cooldown_reduction_potion','专注药水','Potion of Concentration','potion',2),
    ('frag_grenade_t1','破片手雷','Bomb','grenade',2),
    ('fire_grenade_t1','燃烧炸弹','Incendiary Bomb','grenade',2),
]:
    category = dict(healthkit='item_med',potion='item_pot',grenade='item_bomb')[slot]
    _add('give_'+key,zh,en,'给目标发放'+zh,category,-50 if slot=='potion' else -100,score,True,slot)

for key, zh, en, enemy, category, cost in [
    ('rat_ogre','横冲直撞','All the Rage','鼠巨魔','boss',180),
    ('stormfiend','火焰和怒气','Fire and Fury','暴风鼠魔','boss',180),
    ('chaos_troll','消化不良','Bad Indigestion','混沌巨魔','boss',180),
    ('chaos_spawn','恐怖触手','Writhing Horror','混沌卵','boss',180),
    ('minotaur','牛血觉醒','The Bloodkine Wakes','牛头人','boss',180),
    ('corruptor_sorcerer','啜饮灵魂','Soul Drinkers','水蛭','special',150),
    ('vortex_sorcerer','全员上车','All Aboard the Wild Ride','旋风法师','special',100),
    ('gutter_runner','背后捅刀子','Sneaking, Stabbing','刺客','special',150),
    ('pack_master','残酷之钩','Cruel Hooks','钩鼠','special',150),
    ('poison_wind_globadier','屏住呼吸','Hold Your Breath','毒风鼠','special',100),
    ('ratling_gunner','子弹横飞','Gunline','机枪鼠','special',100),
    ('warpfire_thrower','燃烧殆尽','Kill It With Fire','喷火鼠','special',100),
    ('horde_vector_blob','释放奴隶','Release the Slaves','鼠潮','horde',100),
    ('explosive_loot_rats','不稳定品种','Unstable Breed','自爆鼠','special',100),
    ('plague_monks','害虫赞歌','Pestilens Hymn','瘟疫僧','elite',100),
    ('berzerkers','狂战士小队','Berserker Band','狂战士','elite',100),
    ('death_squad_storm_vermin','黑毛游行','Blackfurs on Parade','暴风鼠巡逻队','elite',250),
    ('death_squad_chaos_warrior','重金属',"'Eavy Metal",'混沌勇士巡逻队','elite',250),
    ('loot_rat_fiesta','寻宝','Treasure Hunt','麻袋鼠','loot',0),
]:
    _add('spawn_'+key,zh,en,'生成'+enemy,category,cost,dict(boss=-4,horde=-2,loot=2).get(category,-3))

for key, zh, en, effect, score in [
    ('splitting_enemies','奸奇孪生','Tzeentchian Twins','敌人死亡时分裂',-3),
    ('leash','同袍诅咒','Curse of Comradeship','远离队友会损失生命',-2),
    ('slayer_curse','恐虐印记','Mark of Khorne','击杀叠加攻速和移速，停止击杀会掉血',-2),
    ('bloodlust','污血诅咒','Curse of Tainted Blood','连续击杀会降低生命上限',-3),
    ('realism','凭直觉','Act on Instinct','隐藏界面和轮廓',-2),
    ('darkness','异端的黑暗','Darkness of Heresy','黑暗限制视野',-3),
    ('ticking_bomb','拉诺德的烟花',"Ranald's Sparking Gift",'玩家身边出现定时爆炸',-2),
    ('lightning_strike','雷击','Lightning Strike','战场落雷',-3),
    ('chasing_spirits','追魂幽灵','Chasing Spirit','击杀后出现追击幽灵',-2),
    ('flames','闪耀武器','Weapons Ablaze','敌我攻击附带燃烧',-2),
]:
    _add('vote_activate_'+key,zh,en,effect,'mutator',200 if key in (
        'splitting_enemies','leash','slayer_curse','bloodlust','realism','darkness') else 100,score)


def lookup(template_id):
    if template_id.startswith(DEUS_PREFIX):
        return dict(zh_name='荒原路线', en_name='Chaos Wastes route', effect_zh='选择下一地图节点',
                    category='deus_level',native_cost=0,default_score=0,multiple_choice=False,slot_hint='')
    return TEMPLATES.get(template_id)


def cost_score(cost, category=''):
    if not cost:
        return 0
    if cost >= 200:
        return -3
    if cost >= 160:
        return -4 if category == 'boss' else -3
    if cost > 0:
        return -2
    return 3 if cost <= -200 else 2
