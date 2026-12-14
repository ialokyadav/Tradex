from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from market.services import MarketDataError, get_provider
from .analytics import option_analytics, strategy_payoff
from .data import get_option_chain
from .greeks import black_scholes_greeks
from .ml import train
from .signals import build_recommendation

class OptionsChainView(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    def get(self,request):
        provider=request.query_params.get('provider','upstox')
        try:
            payload=get_option_chain(provider,request.query_params.get('expiry'))
            return Response({**payload,'analytics':option_analytics(payload)})
        except MarketDataError as exc:
            return Response({'detail':str(exc),'source':provider,'status':'UNAVAILABLE'},status=status.HTTP_503_SERVICE_UNAVAILABLE)

class GreeksView(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    def get(self,request):
        try:
            result=black_scholes_greeks(float(request.query_params['spot']),float(request.query_params['strike']),float(request.query_params['days']),float(request.query_params.get('rate','.07')),float(request.query_params['iv']),request.query_params['type'])
            return Response(result)
        except (KeyError,TypeError,ValueError) as exc:
            return Response({'detail':str(exc)},status=status.HTTP_400_BAD_REQUEST)

class StrategyPayoffView(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    def post(self,request):
        try:
            legs=request.data.get('legs') or []
            spots=request.data.get('expiry_spots') or []
            if not spots:
                return Response({'detail':'expiry_spots is required.'},status=status.HTTP_400_BAD_REQUEST)
            return Response({'scenarios':[{'spot':float(spot),'pnl':strategy_payoff(legs,float(spot))} for spot in spots]})
        except (KeyError,TypeError,ValueError) as exc:
            return Response({'detail':str(exc)},status=status.HTTP_400_BAD_REQUEST)

class AIRecommendationView(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    def get(self,request):
        provider_name=request.query_params.get('provider','upstox')
        try:
            provider=get_provider(provider_name)
            candles=provider.candles('NIFTY 50',interval=request.query_params.get('interval','15min'),outputsize=300)
            chain=get_option_chain(provider_name,request.query_params.get('expiry'))
            return Response(build_recommendation(candles,chain,provider_name,request.query_params.get('interval','15min')))
        except (MarketDataError,ValueError) as exc:
            return Response({'signal':'NO TRADE','status':'DATA_UNAVAILABLE','reason':str(exc),'option':None,'entry':None,'stop_loss':None,'targets':[],'execution':'DISABLED_RECOMMENDATION_ONLY'},status=status.HTTP_503_SERVICE_UNAVAILABLE)

class ModelTrainView(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    def post(self,request):
        provider_name=request.data.get('provider','upstox')
        try:
            provider=get_provider(provider_name)
            candles=provider.candles('NIFTY 50',interval=request.data.get('interval','15min'),outputsize=500)
            return Response({'metrics':train(candles,provider_name,request.data.get('interval','15min')),'source':provider_name,'instrument':'NIFTY 50'})
        except (MarketDataError,ValueError,RuntimeError) as exc:
            return Response({'detail':str(exc)},status=status.HTTP_400_BAD_REQUEST)


from .expiry import expiry_analytics
from .risk import calculate_position_risk

class ExpiryAnalyticsView(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    def get(self,request):
        provider_name=request.query_params.get('provider','upstox')
        try:
            chain=get_option_chain(provider_name,request.query_params.get('expiry'))
            candles=get_provider(provider_name).candles('NIFTY 50',interval='1day',outputsize=260)
            return Response(expiry_analytics(chain,candles))
        except (MarketDataError,ValueError) as exc:
            return Response({'detail':str(exc),'status':'UNAVAILABLE'},status=status.HTTP_503_SERVICE_UNAVAILABLE)

class RiskCalculatorView(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    def post(self,request):
        try:
            result=calculate_position_risk(float(request.data['capital']),float(request.data['risk_percent']),float(request.data['entry']),float(request.data['stop_loss']),int(request.data.get('lot_size',1)),float(request.data.get('daily_pnl',0)),request.data.get('max_daily_loss'),float(request.data.get('exposure',0)),request.data.get('max_exposure'))
            return Response(result)
        except (KeyError,TypeError,ValueError) as exc:
            return Response({'detail':str(exc)},status=status.HTTP_400_BAD_REQUEST)


from decimal import Decimal, InvalidOperation
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from .models import SmartAlert

class SmartAlertListCreateView(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request):
        rows=SmartAlert.objects.filter(user=request.user)
        return Response([{'id':a.id,'symbol':a.symbol,'alert_type':a.alert_type,'operator':a.operator,'threshold':str(a.threshold),'provider':a.provider,'option_type':a.option_type,'strike':str(a.strike) if a.strike is not None else None,'is_active':a.is_active,'last_value':str(a.last_value) if a.last_value is not None else None,'triggered_at':a.triggered_at} for a in rows])
    def post(self,request):
        data=request.data
        alert_type=str(data.get('alert_type','')).upper()
        operator=str(data.get('operator','ABOVE')).upper()
        provider=str(data.get('provider','upstox')).lower()
        if alert_type not in dict(SmartAlert.ALERT_TYPES) or operator not in dict(SmartAlert.OPERATORS) or provider not in ('upstox','yahoo'):
            return Response({'detail':'Choose a supported alert type, operator and provider.'},status=status.HTTP_400_BAD_REQUEST)
        try:
            threshold=Decimal(str(data.get('threshold')))
            strike=Decimal(str(data['strike'])) if data.get('strike') not in (None,'') else None
        except (InvalidOperation,KeyError):
            return Response({'detail':'A numeric threshold and, for contract alerts, a numeric strike are required.'},status=status.HTTP_400_BAD_REQUEST)
        option_type=str(data.get('option_type','')).upper()
        if alert_type in (SmartAlert.OPTION_PREMIUM,SmartAlert.OI,SmartAlert.IV) and (strike is None or option_type not in ('CE','PE')):
            return Response({'detail':'Option premium, OI and IV alerts require strike and CE/PE.'},status=status.HTTP_400_BAD_REQUEST)
        if alert_type in (SmartAlert.OPTION_PREMIUM,SmartAlert.PCR,SmartAlert.OI,SmartAlert.IV) and provider != 'upstox':
            return Response({'detail':'Yahoo Finance does not provide the supported NIFTY option-chain alert feed.'},status=status.HTTP_400_BAD_REQUEST)
        alert=SmartAlert.objects.create(user=request.user,symbol=str(data.get('symbol','NIFTY')).upper(),alert_type=alert_type,operator=operator,threshold=threshold,provider=provider,option_type=option_type,strike=strike,instrument_key=str(data.get('instrument_key','')))
        return Response({'id':alert.id,'is_active':alert.is_active,'detail':'Alert saved.'},status=status.HTTP_201_CREATED)

class SmartAlertCheckView(APIView):
    permission_classes=[IsAuthenticated]
    def post(self,request):
        results=[]
        for alert in SmartAlert.objects.filter(user=request.user,is_active=True):
            try:
                provider=get_provider(alert.provider)
                if alert.alert_type==SmartAlert.PRICE:
                    overview=provider.overview()
                    target=alert.symbol.upper()
                    candidates=overview.get('indices',[])+overview.get('stocks',[])
                    item=next((row for row in candidates if str(row.get('symbol','')).upper() in (target, 'NIFTY 50' if target=='NIFTY' else target)),None)
                    if not item: raise MarketDataError('Selected underlying is not present in the provider overview response.')
                    value=float(item.get('value',item.get('price')))
                else:
                    chain=get_option_chain(alert.provider)
                    if alert.alert_type==SmartAlert.PCR:
                        value=option_analytics(chain).get('pcr')
                    else:
                        row=next((item for item in chain['chain'] if alert.strike is not None and float(item['strike'])==float(alert.strike)),None)
                        if not row: raise MarketDataError('Selected strike is not present in the current option chain.')
                        leg=row['call' if alert.option_type=='CE' else 'put']
                        field={SmartAlert.OPTION_PREMIUM:'ltp',SmartAlert.OI:'oi',SmartAlert.IV:'iv'}[alert.alert_type]
                        value=leg.get(field)
                if value is None: raise MarketDataError('The selected data field is unavailable from the provider.')
                triggered=float(value)>=float(alert.threshold) if alert.operator==SmartAlert.ABOVE else float(value)<=float(alert.threshold)
                alert.last_value=Decimal(str(value))
                if triggered:
                    alert.is_active=False
                    alert.triggered_at=timezone.now()
                alert.save(update_fields=['last_value','is_active','triggered_at'])
                results.append({'id':alert.id,'triggered':triggered,'value':value,'threshold':float(alert.threshold),'symbol':alert.symbol,'alert_type':alert.alert_type,'triggered_at':alert.triggered_at})
            except (MarketDataError,ValueError,TypeError) as exc:
                results.append({'id':alert.id,'triggered':False,'status':'UNAVAILABLE','detail':str(exc)})
        return Response({'checked':len(results),'results':results})

class SmartAlertDeleteView(APIView):
    permission_classes=[IsAuthenticated]
    def delete(self,request,alert_id):
        alert=get_object_or_404(SmartAlert,user=request.user,id=alert_id)
        alert.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
