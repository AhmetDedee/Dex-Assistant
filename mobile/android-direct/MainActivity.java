package com.dexassistant.mobile;

import android.app.*;
import android.content.*;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.net.*;
import android.os.*;
import android.security.keystore.*;
import android.speech.RecognizerIntent;
import android.text.*;
import android.util.Base64;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.*;
import java.util.concurrent.*;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import org.json.*;

public final class MainActivity extends Activity {
    static final int BG=0xff07141a, PANEL=0xff102630, INK=0xffefffff, DIM=0xff9fbfc6,
        MINT=0xff62ebca, BUTTON=0xff1c3b48, RED=0xff66303d;
    final ExecutorService worker=Executors.newSingleThreadExecutor();
    final Handler main=new Handler(Looper.getMainLooper());
    SharedPreferences prefs;
    LinearLayout outer, list, apps;
    TextView note, stats;
    EditText command;
    String token="", host, mac="";
    boolean busy, hasApps;
    final Runnable poll=new Runnable(){ public void run(){
        if(!busy&&!token.isEmpty())send("status","",true);
        main.postDelayed(this,30000);
    }};

    int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    GradientDrawable shape(int color,int radius){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;
    }
    <T extends View> T add(LinearLayout parent,T v,int gap){
        boolean row=parent.getOrientation()==LinearLayout.HORIZONTAL;
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(row?0:-1,-2,row?1:0);
        lp.setMargins(0,dp(gap),row&&parent.getChildCount()==0?dp(7):0,0);
        parent.addView(v,lp);return v;
    }
    LinearLayout box(LinearLayout parent,boolean row){
        LinearLayout l=new LinearLayout(this);l.setOrientation(row?0:1);
        if(!row){l.setBackground(shape(PANEL,20));l.setPadding(dp(16),dp(11),dp(16),dp(17));}
        return add(parent,l,row?0:14);
    }
    TextView text(LinearLayout p,String s,int size,int color){
        TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);
        if(size>=17)t.setTypeface(Typeface.DEFAULT_BOLD);
        return add(p,t,5);
    }
    Button button(LinearLayout p,String s,int color,Runnable action){
        Button b=new Button(this);b.setAllCaps(false);b.setTextSize(15);b.setText(s);
        b.setBackground(shape(color,13));b.setTextColor(color==MINT?BG:INK);
        b.setMinHeight(dp(49));b.setPadding(dp(7),dp(9),dp(7),dp(9));
        b.setOnClickListener(v->{v.performHapticFeedback(1);action.run();});
        return add(p,b,9);
    }
    EditText field(LinearLayout l,String hint){
        EditText e=new EditText(this);e.setHint(hint);e.setSingleLine(true);
        e.setTextColor(INK);e.setTextSize(16);e.setHintTextColor(DIM);
        e.setBackground(shape(BG,11));e.setPadding(dp(13),dp(13),dp(13),dp(13));
        e.setFilters(new InputFilter[]{new InputFilter.LengthFilter(600)});
        return add(l,e,10);
    }
    void ask(String s,Runnable yes){
        new AlertDialog.Builder(this).setMessage(s).setNegativeButton("Vazgeç",null)
            .setPositiveButton("Onayla",(d,i)->yes.run()).show();
    }
    public void onCreate(Bundle b){
        super.onCreate(b);
        prefs=getSharedPreferences("dex",0);
        host=prefs.getString("host","");
        mac=prefs.getString("mac","");
        try{token=loadToken();}catch(Exception e){prefs.edit().remove("key").apply();}
        outer=new LinearLayout(this);outer.setOrientation(1);outer.setBackgroundColor(BG);
        outer.setOnApplyWindowInsetsListener((v,in)->{
            v.setPadding(dp(17),in.getSystemWindowInsetTop()+dp(8),dp(17),in.getSystemWindowInsetBottom());return in;
        });
        setContentView(outer);
        TextView title=text(outer,"D.E.X    /    KUMANDA",18,MINT);
        title.setLetterSpacing(.09f);
        note=text(outer,"",14,INK);note.setPadding(0,dp(6),0,dp(9));
        ScrollView sc=new ScrollView(this);outer.addView(sc,new LinearLayout.LayoutParams(-1,0,1));
        list=new LinearLayout(this);list.setOrientation(1);list.setPadding(0,0,0,dp(32));sc.addView(list);
        if(token.isEmpty())pair();else dashboard();
    }
    protected void onResume(){super.onResume();main.post(poll);}
    protected void onPause(){main.removeCallbacks(poll);super.onPause();}
    protected void onDestroy(){worker.shutdownNow();super.onDestroy();}

    void pair(){
        list.removeAllViews();hasApps=false;
        note.setText("İlk bağlantı");
        LinearLayout p=box(list,false);
        text(p,"Bilgisayarla eşleştir",21,INK);
        text(p,"Tailscale açık kalsın. Bilgisayarda Dex → F8 → Tailscale ile eşleştirmeyi başlat. Eski tarayıcı bağlıysa önce F8 ile bağlantıyı kes.",15,DIM);
        EditText addr=field(p,"Tailscale IP adresi");addr.setText(host);
        EditText pin=field(p,"8 haneli kod");
        pin.setInputType(InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_VARIATION_PASSWORD);
        pin.setFilters(new InputFilter[]{new InputFilter.LengthFilter(8)});
        button(p,"Bağlan",MINT,()->{
            String h=addr.getText().toString().trim(),code=pin.getText().toString();
            if(!validHost(h)||!code.matches("[0-9]{8}")){note.setText("Adresi ve 8 haneli kodu kontrol et.");return;}
            host=h;pin.setText("");send("pair",code,false);
        });
        button(p,"Tailscale’i aç",BUTTON,()->{
            try{startActivity(getPackageManager().getLaunchIntentForPackage("com.tailscale.ipn"));}
            catch(Exception e){note.setText("Tailscale’i telefon menüsünden aç.");}
        });
        remoteButton(p);
    }
    private static final String WINDOWS_APP="com.microsoft.rdc.androidx";

    void remoteButton(LinearLayout container){
        button(container,"Uzak Masaüstü   ↗",BUTTON,this::openDesktop);
    }

    void openDesktop(){
        String pc=host;
        if(!validHost(pc))return;
        Intent home=getPackageManager().getLaunchIntentForPackage(WINDOWS_APP);
        if(home==null){
            new AlertDialog.Builder(this).setTitle("Microsoft Windows App")
                .setMessage("Masaüstüne bağlanmak için Windows App’i yükle. Sonra Dex’e dön ve Uzak Masaüstü’ne dokun.")
                .setNegativeButton("Vazgeç",null)
                .setPositiveButton("Google Play",(d,i)->{
                    try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse("https://play.google.com/store/apps/details?id="+WINDOWS_APP)));}
                    catch(ActivityNotFoundException ex){note.setText("Google Play’de Microsoft Windows App’i ara.");}
                }).show();
            return;
        }
        try{vpn();}catch(IOException ex){note.setText("Önce telefonda Tailscale bağlantısını aç.");return;}
        Intent connect=new Intent(Intent.ACTION_VIEW,Uri.parse("rdp://full%20address=s:"+pc+":3389")).setPackage(WINDOWS_APP);
        new AlertDialog.Builder(this).setTitle("Uzak Masaüstü")
            .setMessage("Bilgisayar  ·  "+pc+"\n\nWindows App içinde Windows hesabınla giriş yap. Bilgisayarın kendi ekranı kilitli kalır.\n\nBağlantı otomatik başlamazsa adresi kopyala ve Windows App içinde + → PC ile ekle.")
            .setPositiveButton("Bağlan",(d,i)->{
                try{startActivity(connect);}
                catch(ActivityNotFoundException|SecurityException ex){copyAndOpen(pc,home);}
            })
            .setNeutralButton("Kopyala ve aç",(d,i)->copyAndOpen(pc,home))
            .setNegativeButton("Vazgeç",null).show();
    }

    void copyAndOpen(String pc,Intent home){
        getSystemService(android.content.ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("Dex PC",pc));
        Toast.makeText(this,"PC adresi kopyalandı. Windows App içinde + ile ekle.",Toast.LENGTH_LONG).show();
        try{startActivity(home);}catch(ActivityNotFoundException|SecurityException ex){note.setText("Windows App’i aç ve PC adresini yapıştır.");}
    }

    static boolean validHost(String h){
        if(h.matches("[a-z0-9-]+[.][a-z0-9-]+[.]ts[.]net"))return true;
        if(!h.matches("100[.][0-9]{1,3}[.][0-9]{1,3}[.][0-9]{1,3}"))return false;
        String[] parts=h.split("[.]");
        int a=Integer.parseInt(parts[1]);
        return a>=64&&a<=127&&Integer.parseInt(parts[2])<=255&&Integer.parseInt(parts[3])<=255;
    }
    void dashboard(){
        list.removeAllViews();hasApps=false;
        LinearLayout pc=box(list,false);
        text(pc,"Bilgisayarım",20,INK);
        stats=text(pc,host,14,DIM);
        button(pc,"Bilgisayarı aç · Ekranı uyandır",MINT,()->send("wake","",false));
        remoteButton(pc);
        LinearLayout r=box(pc,true);
        button(r,"Kilitle",BUTTON,()->ask("Oturum kilitlensin mi?",()->send("lock","",false)));
        button(r,"Yenile",BUTTON,()->send("status","",false));
        LinearLayout c=box(list,false);
        text(c,"Dex’e komut ver",18,INK);
        command=field(c,"Örneğin Opera’yı aç");
        r=box(c,true);
        button(r,"Sesle yaz",BUTTON,this::voice);
        button(r,"Gönder",MINT,()->send("command",command.getText().toString().trim(),false));
        LinearLayout a=box(list,false);text(a,"Uygulamalar",18,INK);
        apps=new LinearLayout(this);apps.setOrientation(1);add(a,apps,0);
        LinearLayout yt=box(list,false);text(yt,"YouTube ve medya",18,INK);
        EditText video=field(yt,"Video adı veya bağlantısı");
        button(yt,"Bilgisayarda oynat",BUTTON,()->send("youtube",video.getText().toString().trim(),false));
        String[] media={"prev","play","next","down","mute","up"};
        String[] labels={"Önceki","▶ / Ⅱ","Sonraki","Ses −","Sessiz","Ses +"};
        for(int i=0;i<media.length;i++){
            if(i%3==0)r=box(yt,true);
            final String action=media[i];button(r,labels[i],BUTTON,()->send(action,"",false));
        }
        LinearLayout power=box(list,false);
        text(power,"Güç ve bağlantı",18,INK);
        text(power,"Uyuyan bilgisayar için Ethernet ve aynı yerel ağda Wake-on-LAN desteği gerekir.",14,DIM);
        button(power,"Ağdan uyandır",BUTTON,this::wol);
        button(power,"Hazırda beklet",BUTTON,()->send("hibernate","",false));
        button(power,"Yeniden başlat",BUTTON,()->send("restart","",false));
        button(power,"Bilgisayarı kapat",RED,()->send("off","",false));
        button(power,"Bağlantıyı kes",BUTTON,()->ask("Telefon eşleştirmesi kaldırılsın mı?",()->send("disconnect","",false)));
    }
    void showApps(JSONArray array){
        apps.removeAllViews();hasApps=array.length()>0;
        LinearLayout row=apps;
        for(int i=0;i<array.length();i++){
            if(i%2==0)row=box(apps,true);
            String name=array.optString(i);
            button(row,name,BUTTON,()->send("app",name,false));
        }
        if(!hasApps)text(apps,"Uygulama bulunamadı.",14,DIM);
    }
    void voice(){
        Intent i=new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE,"tr-TR");
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        try{startActivityForResult(i,7);}catch(Exception ex){note.setText("Ses tanıma bu cihazda kullanılamıyor.");}
    }
    protected void onActivityResult(int code,int result,Intent i){
        super.onActivityResult(code,result,i);
        if(code==7&&result==RESULT_OK&&i!=null&&command!=null){
            ArrayList<String> words=i.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            if(words!=null&&!words.isEmpty())command.setText(words.get(0));
        }
    }

    Network vpn() throws IOException{
        ConnectivityManager cm=getSystemService(ConnectivityManager.class);
        for(Network n:cm.getAllNetworks()){
            NetworkCapabilities caps=cm.getNetworkCapabilities(n);
            LinkProperties link=cm.getLinkProperties(n);
            if(caps==null||link==null||!caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN))continue;
            for(LinkAddress a:link.getLinkAddresses()){
                if(validHost(a.getAddress().getHostAddress()))return n;
            }
        }
        throw new IOException("vpn");
    }

    JSONObject request(String action,String value) throws Exception{
        if(!validHost(host))throw new IOException();
        String origin=(host.endsWith(".ts.net")?"https://":"http://")+host+":8765";
        JSONObject json=new JSONObject();
        if(action.equals("pair"))json.put("pin",value);
        else json.put("action",action).put(action.equals("confirm")?"confirm":"text",value);
        HttpURLConnection con=(HttpURLConnection)vpn().openConnection(new URL(origin+"/control"),java.net.Proxy.NO_PROXY);
        try{
            con.setInstanceFollowRedirects(false);con.setUseCaches(false);
            con.setRequestMethod("POST");con.setDoOutput(true);con.setConnectTimeout(6000);con.setReadTimeout(20000);
            con.setRequestProperty("Content-Type","application/json");
            con.setRequestProperty("Origin",origin);
            if(!token.isEmpty())con.setRequestProperty("Authorization","Bearer "+token);
            byte[] bytes=json.toString().getBytes(StandardCharsets.UTF_8);
            con.setFixedLengthStreamingMode(bytes.length);
            try(OutputStream out=con.getOutputStream()){out.write(bytes);}
            int code=con.getResponseCode();
            if(code>=300&&code<400)throw new IOException();
            if(code==403)throw new IOException("origin");
            InputStream stream=code>=400?con.getErrorStream():con.getInputStream();
            if(stream==null)throw new IOException();
            try(InputStream in=stream;ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] buf=new byte[4096];int n;
                while((n=in.read(buf))!=-1){out.write(buf,0,n);if(out.size()>131072)throw new IOException();}
                return new JSONObject(out.toString("UTF-8")).put("code",code);
            }
        }finally{con.disconnect();}
    }

    void send(String action,String value,boolean quiet){
        if(busy){if(!quiet)note.setText("Önceki komut yanıt bekliyor.");return;}
        if((action.equals("command")||action.equals("youtube"))&&value.isEmpty()){
            note.setText("Önce bir komut yaz.");return;
        }
        busy=true;
        if(!quiet)note.setText("Gönderiliyor…");
        worker.execute(()->{
            try{
                JSONObject d=request(action,value);
                main.post(()->{if(!isDestroyed())receive(d,action,quiet);});
            }catch(Exception ex){
                main.post(()->{
                    if(isDestroyed())return;
                    busy=false;
                    note.setText("vpn".equals(ex.getMessage())?"Telefonda Tailscale bağlantısını aç.":
                        "origin".equals(ex.getMessage())?"Adres değişti. F8’deki adresi kontrol et.":
                        "Dex’e ulaşılamadı. Tailscale ve bilgisayardaki Dex’i kontrol et.");
                    if(action.equals("disconnect"))ask("PC yanıt vermedi. Yalnızca telefondaki anahtar silinsin mi? PC’de F8 ile erişimi ayrıca kes.",this::forget);
                });
            }
        });
    }
    void forget(){
        prefs.edit().remove("key").remove("mac").apply();token="";mac="";pair();
    }
    void receive(JSONObject d,String action,boolean quiet){
        busy=false;
        int code=d.optInt("code");
        if(code==401||action.equals("disconnect")&&code==200){
            if(!token.isEmpty())forget();
            note.setText(d.optString("message","Tekrar eşleştir."));return;
        }
        if(d.has("token")){
            token=d.optString("token");
            try{saveToken();}catch(Exception ex){note.setText("Anahtar kaydedilemedi. Yeniden eşleştirme gerekebilir.");}
            dashboard();
        }
        if(d.has("mac")){
            mac=d.optString("mac");prefs.edit().putString("mac",mac).apply();
        }
        if(!quiet||code>=400||action.equals("status")&&note.getText().length()==0)
            note.setText(d.optString("message","Dex bağlı."));
        if(d.has("confirm")){
            ask(d.optString("message")+" Kaydedilmemiş işlerini kontrol et.",()->send("confirm",d.optString("confirm"),false));
            return;
        }
        JSONObject info=d.optJSONObject("desktop");
        if(info!=null){
            String battery=info.isNull("battery")?"":"   ·   Pil %"+info.optInt("battery");
            if(d.has("expiry"))prefs.edit().putString("expiry",d.optString("expiry")).apply();
            stats.setText(info.optString("session")+"   ·   RAM %"+info.optInt("ram")+battery+
                "\nErişim  ·  "+prefs.getString("expiry",""));
            if(!hasApps)send("apps","",true);
        }
        if(d.has("apps"))showApps(d.optJSONArray("apps"));
    }

    SecretKey key() throws Exception{
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
        if(ks.containsAlias("dex"))return (SecretKey)ks.getKey("dex",null);
        KeyGenerator gen=KeyGenerator.getInstance("AES","AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder("dex",KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
             .setBlockModes("GCM").setEncryptionPaddings("NoPadding").build());
        return gen.generateKey();
    }
    void saveToken() throws Exception{
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");cipher.init(Cipher.ENCRYPT_MODE,key());
        cipher.updateAAD(host.getBytes(StandardCharsets.UTF_8));
        byte[] data=cipher.doFinal(token.getBytes(StandardCharsets.UTF_8));
        prefs.edit().putString("host",host).putString("key",Base64.encodeToString(cipher.getIV(),2)+":"+Base64.encodeToString(data,2)).apply();
    }
    String loadToken() throws Exception{
        String val=prefs.getString("key","");
        if(val.isEmpty())return "";
        String[] parts=val.split(":");
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,Base64.decode(parts[0],2)));
        cipher.updateAAD(host.getBytes(StandardCharsets.UTF_8));
        return new String(cipher.doFinal(Base64.decode(parts[1],2)),StandardCharsets.UTF_8);
    }
    void wol(){
        final String address=mac.replace("-","").replace(":","");
        if(!address.matches("[0-9a-fA-F]{12}")){note.setText("Ethernet adresi alınamadı.");return;}
        worker.execute(()->{
            try{
                byte[] data=new byte[102];Arrays.fill(data,0,6,(byte)255);
                for(int i=0;i<96;i++){
                    int j=i%6*2;data[6+i]=(byte)Integer.parseInt(address.substring(j,j+2),16);
                }
                ConnectivityManager cm=getSystemService(ConnectivityManager.class);
                boolean sent=false;
                for(Network n:cm.getAllNetworks()){
                    NetworkCapabilities caps=cm.getNetworkCapabilities(n);
                    if(caps==null||!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)||!caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN))continue;
                    try(DatagramSocket socket=new DatagramSocket()){
                        n.bindSocket(socket);socket.setBroadcast(true);
                        socket.send(new DatagramPacket(data,data.length,InetAddress.getByName("255.255.255.255"),9));
                        sent=true;
                    }
                }
                if(!sent)throw new IOException();
                main.post(()->note.setText("Uyandırma paketi gönderildi. Bilgisayarın açıldığını kontrol et."));
            }catch(Exception ex){main.post(()->note.setText("Yerel Wi-Fi ve Ethernet bağlantısını kontrol et."));}
        });
    }
}
