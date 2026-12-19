# Haberci — Kullanım Kılavuzu

Haberci, kamuya açık kaynaklardaki (haber ajansları, resmî kurumlar, düşünce kuruluşları, GDELT) stratejik gelişmeleri toplar, yapay zekâ ile olay kayıtlarına dönüştürür, kaynaklarını karşılaştırır ve haritada, grafiklerde, raporlarda gösterir.

> **Önce bunu okuyun — sayıları nasıl yorumlamalı?**
> - **Sayılar haber hacmidir, olayların gerçek sıklığı değildir.** Sonuç, hangi kaynakların izlendiğine ve hangi dillerde yayın yaptıklarına bağlıdır (şu an ağırlıklı TR/EN).
> - **Değerlendirme puanı olasılık değildir.** "Bu olayın doğru olma ihtimali %70" anlamına gelmez; kaç bağımsız kaynak, resmî kaynak desteği, çelişki gibi kriterlerin dökümüdür. Döküm her olayda gösterilir.
> - **Konumlar ülke seviyesindedir.** Haritadaki işaret ülkeyi gösterir, olayın tam yerini değil. Sistem kesin konumu olmayan bir olaya koordinat uydurmaz.
> - **Başlık, özet ve çeviriler yapay zekâ ile üretilir.** Kaynakta olmayan ad ve sayılar otomatik olarak reddedilir; yine de önemli kararlar için kaynak metne bakın (her olayda bağlantı var).
> - **Demo veri** arayüzde gösterilmez (sistemde demo veri yoktur).

---

## 1. Giriş

Tarayıcıda **http://127.0.0.1:8090** adresini açın, e-posta ve parolanızla giriş yapın.

- Oturum sekme kapanınca sona erer. Sayfayı yenilemek oturumu kapatmaz.
- Aynı hesapta 15 dakikada 10 hatalı denemeden sonra giriş geçici olarak kilitlenir ("Çok fazla başarısız deneme"). Birkaç dakika bekleyin.
- Sağ üstteki **TR / EN** ile arayüz dili değişir. **Çıkış** tüm oturumlarınızı kapatır.
- Sağ üstte **Çevrimdışı mod** rozeti görünüyorsa sistem kapalı ağda çalışıyordur: yeni haber çekilmez, yalnız yerel veri ve yerel yapay zekâ modeli kullanılır.

### Roller

| Rol | Neler yapabilir |
|---|---|
| Görüntüleyici (viewer) | Olayları, haritayı, analizleri, kaynakları görür; asistana soru sorar |
| Analist (analyst) | + rapor oluşturur ve zamanlar; belge yükler |
| İnceleyici (reviewer) | + Doğrulama Merkezi'nde birleştirir, ayırır, çelişkileri çözer |
| Yönetici (admin) | + kaynak, kategori, yapay zekâ modeli, sistem ayarları; kullanıcı yönetimi |

Yetkiniz olmayan menüler görünmez; işlem düğmesi yetki gerektiriyorsa uyarı çıkar.

### Hesabım ve parola

Sağ üstte e-posta adresinize tıklayınca **Hesabım** açılır. Parolanızı buradan değiştirirsiniz: mevcut parola + yeni parola (iki kez). Yeni parola en az 12 karakter olmalı; e-posta adresiniz veya çok yaygın parolalar kabul edilmez. Değişiklikten sonra tüm oturumlarınız kapanır, yeni parolayla tekrar giriş yaparsınız. Parolanızı unuttuysanız bir yöneticiye başvurun.

**Görsel tercihleri:** "Çatışma ve insani kriz görsellerini bulanıklaştır" varsayılan olarak açıktır; bu kategorilerdeki küçük resimler bulanık görünür, olay sayfasında görsele tıklayınca açılır. Tercih yalnız kullandığınız tarayıcıda saklanır.

---

## 2. Gösterge Paneli

Üst satırdaki **göstergeler**: olay sayısı, bunları anlatan haber sayısı, ülke sayısı, çok kaynaklı / tartışmalı / çelişkili olaylar ve inceleme bekleyenler. Hepsi soldaki filtrelere göre hesaplanır.

### Filtreler (sol panel)
- **Ara:** başlık ve özette metin araması.
- **Başlangıç / Bitiş:** tarih aralığı.
- **Ülkeler:** ülke ekleyin; birden fazla seçilebilir.
- **Kategoriler:** savunma anlaşmaları, askerî tatbikatlar, siber güvenlik vb.
- **Doğrulama:** tek kaynak, çok kaynaklı, resmî kaynak destekli…
- **Yalnız videolu haberler:** en az bir kaynak haberi video içeren olayları gösterir (çatışma kategorisiyle birlikte seçerek savaş/atış görüntülü haberleri bulabilirsiniz).
- **Kayıtlı filtreler:** mevcut filtreyi adlandırıp kaydedin. **Abone olursanız**, filtreye uyan yeni olaylar geldiğinde zil simgesine bildirim düşer (5 dakikada bir kontrol edilir; e-posta gönderilmez).
- **Sıfırla** tüm filtreleri temizler.

Filtreler panelin tamamında ortaktır: harita, zaman çizelgesi, liste ve göstergeler aynı seçimle güncellenir.

### Harita
- Ülke renkleri ve baloncuklar o ülkeyle ilişkili olay sayısını gösterir. Bir ülkeye tıklayınca ülke profili açılır.
- **Ülke bağlantıları** açıkken iki ülkenin **aynı olay kaydında birlikte geçtiği** çizgilerle gösterilir. Bu bir ittifak ya da düşmanlık göstergesi değildir.
- Son 30 günün çatışma olayları haritada gösterilmez, listede görünür (güvenlik gereği gecikme).
- Sınırlar temsilîdir, resmî görüş değildir (Natural Earth, geoBoundaries).
- **Olay yerleri** (sol üstte açılıp kapanır): turuncu alanlar haberde adı geçen olay yerinin ili/ilçesidir (uzaklaştıkça il, yakınlaştıkça ilçe); sarı noktalar adı geçen şehir/kasabanın koordinatıdır — **olayın tam noktası değildir**. Noktaya tıklayınca olay açılır; kümeye tıklayınca yakınlaşır.
- Haritada **yalnız olay yeri** gösterilir. Saldırının iddia edilen çıkış yeri yalnız olay sayfasında, ülke/il düzeyinde "iddia" olarak yazar; askerî unsurların konumu hiçbir yerde gösterilmez.
- Altlık harita (şehir adları, yollar, su alanları) OpenStreetMap verisidir ve **bizim sunucumuzdan** gelir; dış harita servisi kullanılmaz, çevrimdışı da çalışır. Yakınlaştırma en fazla 9 (ülke/il ölçeği); sokak düzeyi yoktur. Altlık kurulu değilse harita yalnız sınırları gösterir.
- Harita yerine "Harita çizilemedi: WebGL kullanılamıyor" uyarısı görürseniz tarayıcıda donanım hızlandırmayı açın (Chrome: Ayarlar → Sistem → "Kullanılabilir olduğunda grafik hızlandırmayı kullan") ve sayfayı yenileyin. Liste ve filtreler haritasız da çalışır.

### Zaman çizelgesi
Gün / hafta / ay seçin. Grafikte fareyle bir aralık seçerseniz (fırça) tarih filtresi o aralığa ayarlanır.

### Olay listesi
Her satırda kategori, tarih, başlık, ülkeler, kaynak sayısı ve doğrulama etiketi var. "Tarih yok" yazıyorsa olay tarihi kaynakta geçmiyordur; parantez içindeki yayın tarihidir. Yayın tarihine, olay tarihine veya kaynak sayısına göre sıralanabilir. **Video** etiketi, kaynak haberlerden en az birinin video içerdiğini gösterir.

---

## 3. Olay ayrıntısı

Listeden bir olaya tıklayın.

- **Başlık ve özet** (TR/EN), kategori, olay durumu (açıklandı, imzalandı, sürüyor…), olay tarihi ve kesinliği (gün / ay / yıl).
- **Görsel:** haber kaynağı beslemesinde bir görsel veriyorsa özetin üstünde ve kaynak listesinde gösterilir (olay listesinde küçük resim). Görselin hakları yayımcıya aittir; altında kaynak adı ve bağlantısı yazar. Görsel Haberci sunucusu üzerinden gelir, tarayıcınız yayımcının sitesine bağlanmaz. Her haberde görsel yoktur: AA görselleri haber sayfasından alınır (yalnız olaya bağlanan haberler için); RAND ve GDELT görsel vermez; bazı siteler (ör. ABD Savunma Bakanlığı görsel sunucusu, Defense News görselleri) otomatik indirmeye izin vermediği için gösterilmez. Çevrimdışı modda yeni görsel indirilmez.
- **Video:** kaynak listesinde videolu haberin altında "Videoyu … sayfasında izle" bağlantısı, süre ve künye görünür. Video Haberci içinde oynatılmaz; bağlantı yeni sekmede yayımcının (veya YouTube/Vimeo/DVIDS) sayfasını açar — bu durumda tarayıcınız o siteye bağlanır. "tahmini" notu, videonun yalnız haber adresinden tahmin edildiğini belirtir. "Video kaynağında yayından kaldırıldı" yazıyorsa bağlantı ve küçük resim silinmiştir.
- **Kaynaklar:** olayı anlatan her haber, bağlantısıyla. Bağlantılar yeni sekmede açılır; Haberci kaynak sayfasını kendisi yüklemez.
- **Kanıt:** yapay zekânın çıkardığı her iddia (ülke, kurum, yer, tarih) kaynaktan **birebir alıntıyla** gösterilir. Alıntı kaynakta bulunamadıysa alan boş bırakılmıştır.
- **Değerlendirme dökümü:** bağımsız kaynak sayısı, resmî kaynak, doğrulama, çelişkiler; her kriterin neden puan aldığı. *Bu bir olasılık değildir.*
- **Geçmiş:** birleştirme, ayırma, inceleme kararları.

Aynı ajansın haberini yeniden yayımlayan siteler tek bağımsız kaynak sayılır.

---

### Olay sayfasında konumlar
Her yer için: rolü (olay yeri / adı geçen / iddia edilen çıkış), hassasiyet (ülke, il, ilçe, şehir), il/ilçe adı ve varsa koordinat. Yer bulunamadıysa nedeni yazar (gazetecide yok, birden çok aynı adlı yer, mahalle/köy gibi şehir altı). Son 30 günün çatışma olaylarında koordinat gösterilmez, ilçe düzeyinde kalır.

## 3b. Güvenlik (seyahat ve izleme)
Üst menüde **Güvenlik**.
- **Güvenlikle ilgili olay yoğunluğu:** il ya da ilçe bazında, seçilen dönemde (7/30/90 gün) yeri bildirilen çatışma, insani kriz ve askerî tatbikat olaylarının sayısı. Renk: 1 / 2–4 / 5–9 / 10+. Bir alana tıklayınca seyahat kontrolü açılır.
- **Yer ara:** şehir, il ya da ilçe adının başını yazın (en az 2 harf). **Kontrol et** o yerin ilçesini/ilini özetler: son 7/30/90 günün sayıları, kategori dökümü, son olaylar, komşu alanlar.
- **İzle:** il/ilçe için doğrudan; şehir için "İzleme yarıçapı" (1–200 km) ile. Bölgenizde yeni bir güvenlikle ilgili olay bildirildiğinde zil simgesine bildirim gelir (5 dakikada bir kontrol). Bölgeleri yalnız siz görürsünüz; kutuyla duraklatıp **Sil** ile kaldırabilirsiniz. Ev adresi girilmez; merkez her zaman gazetecideki bir yerleşimdir.
- **Sınırlar:** sayılar haberlerde bildirilen olaylardır; olasılık, risk puanı ya da resmî seyahat tavsiyesi değildir. Kategori YZ tarafından atanır ve hatalı olabilir (ör. hava durumu haberi "insani kriz" sayılabilir). Kuvvet konumları ve atış/fırlatma noktaları hiçbir zaman gösterilmez; son 30 günün çatışma olayları yalnız il/ilçe olarak sayılır ve izleme bölgesiyle de yalnız ilçe düzeyinde eşleşir. Seyahat öncesi resmî uyarıları (T.C. Dışişleri Bakanlığı vb.) kontrol edin.

### Görsellerden konum önerisi (olay sayfası)
Olayın haber görselleri varsa **Görsellerden konum önerileri** paneli görünür. İnceleme yetkisi olanlar **Konum önerisi al** der; yerel görsel model fotoğraftaki tabelaları/yazıları ve tanınan yerleri okuyup yer **adı** önerir (koordinat önermez). Her öneri bir dayanakla gelir: *görünen yazı* (fotoğrafta okunan yazıyla doğrulandı), *tanınan yer*, *yalnız başlık* ya da *doğrulanmadı*. Gazetecide bulunan öneriyi **Onayla** ile olay yeri olarak eklersiniz; uymuyorsa **Önerileri reddet**.
- Asker, askerî araç/gemi/uçak, hava savunması ya da atış/fırlatma görünen fotoğraflar **konumlandırılmaz** (yer bilgisi hiç saklanmaz). Askerî tesis görünen fotoğraflarda öneriler en fazla ilçe düzeyindedir.
- Model sırayla çalışır (GPU); kuyrukta haber işleme varsa birkaç dakika sürebilir.
- **EXIF:** her görselin altında çekim zamanı, kamera ve yazılım görünür. Fotoğraf olaydan eskiyse *yeniden kullanılmış olabilir* uyarısı, düzenleme yazılımı izi varsa uyarı çıkar. GPS koordinatı hiç gösterilmez ve saklanmaz; yalnız *kamera GPS (ilçe)* önerisi olarak gelir.
- **Görsel ekle:** başka yerden gelen bir fotoğrafı olaya ekleyip öneri isteyebilirsiniz (JPEG/PNG/WebP/GIF, en fazla 20 MB). Fotoğrafta GPS varsa, eleme geçince tarayıcı orijinali bir kez daha gönderir ve ilçe önerisi eklenir. Sayfayı kapattıysanız aynı dosyayı yeniden seçmeniz istenir.

## 4. Doğrulama Merkezi

İnceleyici yetkisi gerekir (görüntüleyiciler listeyi görür ama işlem yapamaz).

- **İnceleme kuyruğu:** çelişkili, tartışmalı, aday eşleşmesi olan veya henüz incelenmemiş olaylar, önem sırasıyla.
- **Aday eşleşmeler:** sistemin "aynı olay olabilir" dediği ama emin olmadığı çiftler. Benzerlik puanı ve gerekçe gösterilir. **Evet, birleştir** veya **Hayır, farklı olaylar** seçin.
- **Ayırma:** yanlışlıkla birleşmiş bir olayda, olay sayfasında ayrılacak kaynakları seçip **Seçili kaynakları ayrı olaya ayır** düğmesine basın.
- **Çelişkiler:** kaynaklar tarih veya rakamda uyuşmuyorsa olay sayfasında gösterilir; inceleyici orada notla **Çözüldü** veya **Yok say** olarak işaretler (gerekirse **Yeniden aç**).

İnsan kararları kalıcıdır: otomatik eşleştirme sizin ayırdığınız veya reddettiğiniz bir çifti bir daha birleştirmez.

---

## 5. Analiz, ülke profili, ikili ilişki

- **Analiz:** ülke sıralaması, kategori ve doğrulama dağılımı, zaman içindeki değişim.
- **Ülke profili** (haritada ülkeye tıklayın): olay sayıları, kategoriler, en sık geçen kuruluşlar, Dünya Bankası göstergeleri (savunma harcaması vb.; en son yıl, CC BY 4.0).
- **İkili ilişki:** ülke profilinde "karşılaştır" ile ikinci ülkeyi seçin; iki ülkenin birlikte geçtiği olaylar ve kategorileri.

Her istatistiğin altında **Veri:** satırı vardır: kaç kayda dayandığı, kaç kaynaktan geldiği, demo verinin dahil olup olmadığı ve ne zaman hesaplandığı.

---

## 6. Bilgi Grafiği

Ülkeler, kuruluşlar ve olaylar arasındaki bağlantılar.

- Açılışta **genel görünüm** gelir: en sık geçen 40 ülke ve kuruluş. Çizgi kalınlığı, birlikte geçtikleri olay sayısıdır.
- Bir ülke veya kuruluşa tıklayınca grafik onun etrafında yeniden kurulur; olaya tıklayınca olay sayfası açılır.
- Üstten ülke seçebilir veya kuruluş arayabilirsiniz. Düğümleri sürükleyip yakınlaştırabilirsiniz.

Bağlantı = aynı olay kaydında birlikte geçme. İttifak, düşmanlık veya ilişki türü anlamına gelmez.

---

## 7. YZ Asistanı

Toplanan haberler hakkında doğal dille soru sorun (Ctrl+Enter ile gönderin).

- Yanıt **yalnız sistemdeki kaynak belgelerden** üretilir; internette arama yapılmaz.
- Her cümle bir kaynak parçasına atıflıdır ve o parçadan birebir alıntı içerir. Alıntısı veya atfı olmayan cümleler ve kaynakta geçmeyen sayılar yanıttan çıkarılır.
- Sistem cümlenin **anlamını** otomatik doğrulayamaz; önemli bilgiyi sağdaki kaynak parçasından kontrol edin.
- İsterseniz panel filtrelerini (tarih, ülke, kategori) soruya uygulayabilirsiniz.
- Yanıt genelde 10–15 saniye sürer; sistem yoğunsa daha uzun.
- Asistan tek turludur (önceki soruyu hatırlamaz).

---

## 8. Raporlar

Analist yetkisi gerekir.

1. **Yeni rapor:** tür seçin — günlük, haftalık, aylık, ülke raporu veya özel tarih aralığı. İsterseniz panel filtrelerini uygulayın.
2. **Rapor oluştur.** Rapor, oluşturulduğu andaki verinin **donmuş bir kopyasıdır**; sonradan gelen haberler eklenmez.
3. İndirme biçimleri: **PDF, Word (DOCX), Excel (XLSX), CSV, JSON, GeoJSON, HTML**. Hepsi aynı içerikten üretilir.

- Raporda en yüksek puanlı 200 olay listelenir; dönem yayın tarihine göredir.
- Her raporda okuma notları vardır (puan olasılık değildir, kapsam yanlılığı, tek kaynaklı olaylar, YZ metni, ülke seviyesi konum).
- **Zamanla:** aynı ayarlarla günlük / haftalık / aylık otomatik rapor. Hazır olunca zile bildirim gelir. Zamanlamayı silmek eski raporları silmez.
- Raporlarınızı yalnız siz görürsünüz.

---

## 9. Kaynaklar

İzlenen kaynakların listesi: tür, durum (etkin / pasif), son başarılı çekim, son hata.

- Pasif kaynakların çoğu bir erişim anahtarı veya kullanım izni bekliyordur; sistem ücretli veya giriş gerektiren kaynakların erişim kontrolünü aşmaz.
- Yöneticiler kaynak ekleyip düzenleyebilir ve elle çekim başlatabilir. Sistem siteye `robots.txt` ve hız sınırlarına uyarak erişir.

---

## 10. Belgeler (belge yükleme)

Analist ve yöneticiler menüde **Belgeler**'i görür. Elinizdeki bir raporu, bildiriyi veya makaleyi sisteme ekler; belge haberler gibi yapay zekâ işleminden geçip olaya dönüşür.

- Desteklenen türler: **PDF, DOCX, TXT, HTML**; en fazla 10 MB. Tür dosyanın içeriğinden anlaşılır, uzantı değiştirmek işe yaramaz. Kaydedilmiş web sayfasında yalnız makale metni alınır; menü ve alt bilgi atılır.
- Kaynak seçmezseniz özgün bağlantının sitesinden tanınmaya çalışılır (ör. ec.europa.eu → Avrupa Komisyonu, resmî kaynak).
- Taranmış (yalnız resim içeren) PDF, şifreli PDF ve makrolu Word dosyası kabul edilmez. Metin tanıma (OCR) yoktur.
- İsteğe bağlı alanlar: başlık, dil, yayın tarihi, kaynak, özgün bağlantı, not. Özgün bağlantı verirseniz aynı bağlantı ikinci kez yüklenemez; aynı dosya da ikinci kez yüklenemez ("zaten sistemde").
- Yüklenen belge listede **Sırada** görünür; birkaç dakika içinde işlenir ve olay oluşursa bağlantısı çıkar. Aynı olay sistemde varsa belge ona kaynak olarak eklenir ya da Doğrulama Merkezi'ne aday düşer; yoksa "elle eklendi" kökenli yeni olay oluşur.
- Yalnız çıkarılan metin saklanır; dosyanın kendisi saklanmaz.

---

## 11. Kullanıcılar (yönetici)

Yöneticiler menüde **Kullanıcılar**'ı görür.

- **Yeni kullanıcı:** e-posta, ad, ilk parola ve rol(ler). İlk parolayı kişiye güvenli bir yoldan iletin; kişi giriş yapınca Hesabım'dan değiştirir.
- **Rol değiştirme:** satırdaki rol kutuları. Her kullanıcının en az bir rolü olur.
- **Devre dışı bırak / Etkinleştir:** devre dışı hesap giriş yapamaz. Kullanıcılar silinmez; geçmiş kayıtlar (denetim kaydı) korunur.
- **Parola sıfırla:** unutulan parola için yeni parola belirlenir.
- Rol değişikliği, devre dışı bırakma ve parola sıfırlama kişinin açık oturumlarını hemen kapatır.
- Kendinizi devre dışı bırakamaz, kendi yönetici rolünüzü kaldıramazsınız; sistemde her zaman en az bir etkin yönetici kalır.

---

## 11a. Kuyruk (yönetici)

Yalnız yöneticiler görür. Toplanan haberlerin yapay zekâ işleme hattındaki durumunu gösterir.

- **Üst kutular:** sırada bekleyen haber sayısı (ve bunların kaçı videolu), son 1 saatte / 24 saatte işlenen, tahmini bitiş (son saatin hızıyla; yeni haber geldikçe uzar), en eski bekleyen haber.
- **Liste:** durum (varsayılan *Sırada*), kaynak, başlıkta arama ve **Yalnız videolu** ile süzülür. Sıra ülke önceliğine göredir, eşitlikte en yeni yayımlanan önce; **Sıra** sütunu yaklaşık yerini gösterir. İşlenmiş haberlerde **olaya git** bağlantısı çıkar.
- **Ülke önceliği:** yapay zekânın hangi haberi önce okuyacağını belirler. Grupların ağırlığını değiştirin, ülke ekleyip çıkarın, **Kaydet**'e basın; bekleyen haberler hemen yeniden sıralanır (işçiye gönderilmiş en çok ~20 haber yerinde kalır). Gruplarda olmayan ülkeler, son 30 gündeki olay sayısına göre kendiliğinden ağırlık alır. **En yeni haberlere ayrılan pay**, diğer ülkelerin tümüyle beklemesini önler. Hiçbir haber silinmez; puan önem ya da doğruluk ölçüsü değildir.
- **Öne al:** bekleyen veya hata almış bir haberi sonraki işlenecekler arasına alır (birkaç dakika içinde). Denetimler aynen uygulanır; haber yine *İlgisiz* çıkabilir. Bir haber bir saat içinde yalnız bir kez öne alınır; işlem denetim kaydına yazılır.

## 12. Sık sorulanlar

**Haritada bir olay neden yok?** Son 30 günün çatışma olayları haritada gecikmeli gösterilir; ayrıca olaya ülke atanamamışsa haritada görünmez. İkisi de listede vardır.

**Aynı olay iki kez görünüyor.** Farklı dillerdeki haberler bazen otomatik birleşmez; Doğrulama Merkezi'nde aday eşleşme olarak çıkar. İnceleyici birleştirebilir.

**Türkçe çeviride terim hatası var.** Yerel yapay zekâ modelinin Türkçesi bazı askerî/diplomatik terimlerde zayıftır. Orijinal başlık ve kaynak bağlantısı her zaman olay sayfasındadır.

**Bir haber çok kısa özetlenmiş.** RSS kaynakları çoğu zaman yalnız başlık ve kısa özet verir; tam metin çekilmez. Kanıt bu yüzden sınırlı olabilir.

**Rakamlar neden diğer veritabanlarından farklı?** Haberci haberleri sayar, olayları değil; izlenen kaynaklara bağlıdır. Göstergeler (savunma harcaması vb.) Dünya Bankası'ndandır ve kaynakları ayrıca belirtilir.

---

Teknik işletim (kurulum, çevrimdışı mod, veri paketleri, izleme): `OPERATIONS.md`. Proje durumu ve bilinen sınırlar: `PROJECT_STATUS.md`.
