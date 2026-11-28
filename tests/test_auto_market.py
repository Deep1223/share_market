import unittest
from datetime import datetime, date
from app import auto_market_worker as worker


class MarketTests(unittest.TestCase):
    def test_neo_javascript_timestamp(self):
        expected = int(datetime(2026,11,27,5,30,tzinfo=worker.IST).timestamp()*1000)
        self.assertEqual(worker.epoch_ms('Fri Nov 27 2026 05:30:00 GMT+0530 (India Standard Time)'), expected)

    def test_exchange_expiry_epochs(self):
        self.assertEqual(worker.expiry_date('1483021800','nse_fo'),'2026-12-29')
        self.assertEqual(worker.expiry_date('1803081599','mcx_fo'),'2027-02-19')

    def test_real_option_metadata_whole_lot(self):
        row = worker.normalize_instrument({'pSymbol':'45180','pTrdSymbol':'ADANIPORTS26DEC2640CE','pOptionType':'CE','lLotSize':'475','lExpiryDate ':'1483021800'},'nse_fo', date(2026,11,28))
        self.assertTrue(row['tradable'])
        self.assertEqual(row['lot_size'],475)
        self.assertEqual(row['asset_class'],'option')

    def test_unverified_currency_units_are_none(self):
        row=worker.normalize_instrument({'pSymbol':'1','pTrdSymbol':'USDINR27JANFUT','pExpiryDate':'1485527400'},'cde_fo')
        self.assertIsNone(row['price_multiplier'])

    def test_forming_and_invalid_candles_rejected(self):
        stamp=1795850000
        bars=worker.normalize_bars([[stamp,100,101,99,100,10],[stamp+60,100,90,99,100,10]],'1min','nse_cm',stamp*1000+59_999)
        self.assertEqual(bars,[])

    def test_unknown_id_and_order_operation_rejected(self):
        with self.assertRaises(ValueError): worker.split_id('nse_cm|1;DROP TABLE x')
        with self.assertRaises(ValueError): worker.execute(object(),'place_order',{})

    def test_missing_quote_time_is_stale(self):
        q=worker.normalize_quote({'exchange':'nse_cm','exchange_token':'1','ltp':100},['nse_cm|1'],1795850000000)
        self.assertTrue(q['stale'])

    def test_missing_derivative_lot_is_not_tradable(self):
        row=worker.normalize_instrument({'pSymbol':'1','pTrdSymbol':'NIFTY26DECFUT','pExpiryDate':'29Dec2026'},'nse_fo',date(2026,11,28))
        self.assertFalse(row['tradable'])

    def test_non_rate_limit_error_keeps_its_meaning(self):
        self.assertNotIn('rate limit',worker.safe_error({'StatusCode':400,'rateLimit':{'Remaining':99}}).lower())

    def test_index_names_map_back_to_catalogue_ids(self):
        q=worker.normalize_quote({'exchange':'nse_cm','exchange_token':'Nifty 50','ltp':25000,'lstup_time':'Mon Jan 01 1900 00:00:10 GMT+0000 (GMT)'},['nse_cm|26000'],1795850000000)
        self.assertEqual(q['id'],'nse_cm|26000')
        self.assertIsNone(q['market_ts'])
        self.assertTrue(q['stale'])

    def test_currency_multiplier_requires_provider_and_contract_agreement(self):
        row={'pSymbol':'2','pTrdSymbol':'USDINR26DECFUT','pSymbolName':'USDINR','pInstType':'FUTCUR','lLotSize':'1','lMultiplier ':'1000','pExpiryDate':'29Dec2026'}
        good=worker.normalize_instrument(row,'cde_fo',date(2026,11,28))
        self.assertEqual(good['price_multiplier'],1000)
        self.assertIsNone(worker.normalize_instrument({**row,'lMultiplier ':'1'},'cde_fo')['price_multiplier'])
        self.assertIsNone(worker.normalize_instrument({**row,'pSymbolName':'EURUSD'},'cde_fo')['price_multiplier'])
