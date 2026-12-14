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
            return Response(build_recommendation(candles,chain))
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
            return Response({'metrics':train(candles),'source':provider_name,'instrument':'NIFTY 50'})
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
