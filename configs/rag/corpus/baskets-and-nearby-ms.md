# Bakul Belian dan Kedai Berdekatan

## Bakul belian disimpan dalam pelayar

Bakul Bijak membolehkan pengguna menyimpan senarai belian terus dalam pelayar (`bakul.basket.v1`) tanpa memerlukan akaun. Hanya kod barang, nama sumber tepat, unit harga, dan kuantiti yang disimpan secara setempat. Harga tidak pernah disimpan dalam storan pelayar; rekod harga terkini diambil daripada API setiap kali anda menekan perbandingan. Jika storan pelayar disekat, bakul masih boleh disunting dan dibandingkan dalam memori bagi lawatan semasa.

## Peraturan kuantiti bakul dan pembundaran sen

Satu bakul boleh menyimpan sehingga **50 jenis barang berbeza**, dengan kuantiti maksimum **100 unit harga** bagi setiap barang. Barang segar `1kg` yang disemak membenarkan kuantiti perpuluhan dalam gandaan `0.01` (antara `0.01` hingga `100`), manakala barang berpek penuh seperti telur `30 biji` hanya membenarkan bilangan bulat (gandaan `1`, antara `1` hingga `100`). Kos setiap baris dikira menggunakan aritmetik perpuluhan tepat dan dibundarkan kepada sen terdekat (`ROUND_HALF_UP`) sebelum dijumlahkan.

## Anggaran kedai lengkap berbanding subjumlah separa

Hanya kedai yang mempunyai rekod harga terkini yang layak bagi **semua barang dalam bakul** dimasukkan ke dalam kedudukan **Anggaran kedai lengkap**, disusun mengikut jumlah penuh terendah. Kedai yang tiada rekod bagi satu atau lebih barang disenaraikan berasingan di bawah **Kedai tanpa harga bagi sesetengah barang** mengikut bilangan liputan. Kedai separa memaparkan label **Subjumlah** bersama senarai barang tanpa harga; subjumlah ini tidak boleh dibandingkan terus dengan jumlah penuh kerana harga yang tiada kekal tidak diketahui, bukan `RM0`.

## Harga minimum setiap barang secara teori

Di bawah anggaran satu kedai, Bakul Bijak memaparkan **Harga minimum setiap barang**, iaitu anggaran teori yang menggabungkan harga terendah yang layak bagi setiap barang daripada beberapa kedai berbeza. Anggaran ini tidak mengambil kira jarak atau masa perjalanan, tol, kos penghantaran, promosi tanpa rekod, atau ketersediaan stok, dan bukan laluan membeli-belah yang optimum.

## Penapis kedai berdekatan dan jarak garis lurus

Pada halaman Bakul, pengguna boleh menghidupkan pilihan **Kedai berdekatan** untuk menapis kedai dalam radius **3 km, 5 km, atau 10 km** dalam kawasan perbandingan yang dipilih. Anda boleh menggunakan lokasi peranti (kekal dalam memori tab semasa sahaja dan tidak disimpan dalam bakul atau URL) atau memilih kedai permulaan yang disemak. Jarak dikira sebagai anggaran **garis lurus (great-circle)** dan bukan jarak atau masa pemanduan sebenar.

## Lokasi kedai disahkan berbanding anggaran dan panduan arah

Koordinat kedai disimpan secara berasingan daripada keluaran harga dan disemak menggunakan kod premis, nama, alamat, dan daerah yang tepat. Kedai dengan lokasi bangunan atau pintu masuk yang **disahkan** menyediakan pautan panduan arah Google Maps dan Waze bagi perbandingan hari ini pada keluaran data aktif. Sesetengah kedai mempunyai lokasi **anggaran** daripada alamat yang dilabel dengan jelas dan boleh mempengaruhi sama ada kedai tersebut masuk dalam radius. Kedai tanpa lokasi yang layak dikecualikan dan dilaporkan dalam kiraan liputan. Perbandingan tarikh lampau mengekalkan jarak tetapi mematikan panduan arah.
