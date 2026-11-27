//+------------------------------------------------------------------+
//| CandleCastCalendar.mq5                                           |
//| Exports MetaTrader 5's economic calendar (USD, EUR, GBP events,  |
//| medium and high importance) to a CSV in the terminals' common    |
//| Files folder, for CandleCast's research (docs/knowledge/04).     |
//| Times are written as trade-server time in seconds, as the        |
//| calendar gives them; app/mt5_feed.utc_ms turns them into UTC.    |
//| Values are as published: actual, forecast, previous, revised.   |
//+------------------------------------------------------------------+
#property script_show_inputs
#property strict

input datetime From = D'2010.01.01 00:00';   // first event time (server time)
input string   FileName = "candlecast_calendar.csv";

string Num(const long v)
  {
   if(v == LONG_MIN)
      return "";
   return DoubleToString(v / 1000000.0, 6);
  }

string Clean(string s)
  {
   StringReplace(s, ";", ",");
   StringReplace(s, "\n", " ");
   StringReplace(s, "\r", " ");
   return s;
  }

void OnStart()
  {
   string currencies[] = {"USD", "EUR", "GBP"};
   int f = FileOpen(FileName, FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON);
   if(f == INVALID_HANDLE)
     {
      Print("CandleCastCalendar: cannot open ", FileName, " error ", GetLastError());
      return;
     }
   FileWriteString(f, "value_id;event_id;server_time;currency;event;importance;time_mode;actual;forecast;previous;revised_previous;impact\n");
   int rows = 0;
   for(int c = 0; c < ArraySize(currencies); c++)
     {
      MqlCalendarValue values[];
      int n = CalendarValueHistory(values, From, TimeTradeServer(), NULL, currencies[c]);
      if(n < 0)
        {
         Print("CandleCastCalendar: ", currencies[c], " failed, error ", GetLastError());
         continue;
        }
      for(int i = 0; i < n; i++)
        {
         MqlCalendarEvent ev;
         if(!CalendarEventById(values[i].event_id, ev))
            continue;
         if(ev.importance != CALENDAR_IMPORTANCE_HIGH && ev.importance != CALENDAR_IMPORTANCE_MODERATE)
            continue;
         if(ev.type == CALENDAR_TYPE_HOLIDAY)
            continue;
         string line = StringFormat("%I64u;%I64u;%I64d;%s;%s;%d;%d;%s;%s;%s;%s;%d\n",
                                    values[i].id, values[i].event_id, (long)values[i].time, currencies[c],
                                    Clean(ev.name), (int)ev.importance, (int)ev.time_mode,
                                    Num(values[i].actual_value), Num(values[i].forecast_value),
                                    Num(values[i].prev_value), Num(values[i].revised_prev_value),
                                    (int)values[i].impact_type);
         FileWriteString(f, line);
         rows++;
        }
      Print("CandleCastCalendar: ", currencies[c], " ", n, " values read");
     }
   FileClose(f);
   Print("CandleCastCalendar: wrote ", rows, " rows to Common\Files\\", FileName);
   MessageBox("CandleCast calendar export done: " + IntegerToString(rows) + " events.", "CandleCast", MB_OK);
  }
