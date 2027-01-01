boolean append(int i,java.nio.ByteBuffer in,long ts) {
      int second=(int)((ts%SIZE)/1000);
      int a=i*15+second/64;long bit=1L<<(second%64);
      if((ticks[a]&bit)!=0)throw new IllegalStateException("duplicate grid tick");
      ticks[a]|=bit; counts[i]++;
      if(i==0){
        double x=in.getDouble();
        kw+=x; station+=in.getDouble();pv+=in.getDouble();dirty|=x<0;
      } else if(i==1){
        double v=in.getDouble(), c=in.getDouble(), s=in.getDouble();
        veh+=v;chg+=c;
        if(!Double.isNaN(s)){soc+=v*s;weight+=v;}
      } else {
        int j=(i-2)*4;
        double t=in.getDouble(),o=in.getDouble(),f=in.getDouble(),w=in.getDouble();
        in.getDouble(); // swap_orders is carried intact; the original aggregation omits it.
        pile[j]+=t;pile[j+1]+=o;pile[j+2]+=f;pile[j+3]+=w;dirty|=abnormalPile(i-2,t,o,f,w);
      }
      return true;
    }
