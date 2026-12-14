from .analytics import option_analytics
from .ml import predict, shap_explanation

def build_recommendation(candles, chain, provider_name='upstox', interval='15min'):
    model = predict(candles, provider_name, interval)
    if not model.get('available'):
        return {'signal':'NO TRADE','status':'MODEL_UNAVAILABLE','reason':model.get('reason'),'option':None,'entry':None,'stop_loss':None,'targets':[],'explanations':[],'model':model,'execution':'DISABLED_RECOMMENDATION_ONLY'}
    analytics = option_analytics(chain)
    bull, bear = model['bullish_score'], model['bearish_score']
    if max(bull, bear) < .58 or abs(bull-bear) < .12:
        return {'signal':'NO TRADE','status':'LOW_CONVICTION','reason':'Directional model scores do not clear configured confidence and separation thresholds. Scores are not calibrated probabilities.','option':None,'entry':None,'stop_loss':None,'targets':[],'explanations':['Abstention rule prevented a directional recommendation.'],'model':model,'analytics':analytics,'execution':'DISABLED_RECOMMENDATION_ONLY'}
    side = 'CE' if bull > bear else 'PE'
    candidates=[]
    for row in chain.get('chain',[]):
        leg=row.get('call' if side=='CE' else 'put',{})
        premium=leg.get('ask') or leg.get('ltp')
        if premium and premium>0 and leg.get('instrument_key'):
            candidates.append((abs(row['strike']-chain['atm_strike']),row['strike'],leg,premium))
    if not candidates:
        return {'signal':'NO TRADE','status':'CONTRACT_UNAVAILABLE','reason':'No valid broker-returned option contract and ask/last traded premium was available.','option':None,'entry':None,'stop_loss':None,'targets':[],'explanations':['A real contract and premium are mandatory.'],'model':model,'analytics':analytics,'execution':'DISABLED_RECOMMENDATION_ONLY'}
    _,strike,contract,entry=min(candidates,key=lambda item:item[0])
    stop=round(entry*.75,2)
    risk=round(entry-stop,2)
    explanation=[f'XGBoost directional scores: bullish {bull:.1%}, bearish {bear:.1%}, neutral {model["neutral_score"]:.1%}; these are uncalibrated model scores.',f'PCR {analytics.get("pcr")} and max-pain strike {analytics.get("max_pain")} are context only, not standalone triggers.',f'Nearest ATM {side} selected at strike {strike}; entry uses broker ask when available, otherwise broker LTP.', 'Stop is a mechanical 25% premium-risk level; targets are 1R, 2R and 3R, not model-predicted prices.']
    shap=shap_explanation(candles)
    if isinstance(shap,list):
        explanation.extend([f'SHAP {item["feature"]}: {item["contribution"]:+.4f}' for item in shap])
    return {'signal':side,'status':'RECOMMENDATION_ONLY','reason':'Rule gates passed. Review spread, liquidity, expiry and risk manually.','option':{'type':side,'strike':strike,'expiry':chain.get('expiry'),'instrument_key':contract['instrument_key'],'ltp':contract.get('ltp'),'bid':contract.get('bid'),'ask':contract.get('ask')},'entry':round(entry,2),'stop_loss':stop,'targets':[round(entry+risk*m,2) for m in (1,2,3)],'risk_per_unit':risk,'risk_reward':[1,2,3],'explanations':explanation,'model':model,'analytics':analytics,'execution':'DISABLED_RECOMMENDATION_ONLY'}
