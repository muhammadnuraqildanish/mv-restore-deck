# Keep Chaquopy JNI bridge and MV Restore Deck Kotlin <-> Python/WebView hooks
-keep class com.chaquo.python.** { *; }
-keep class io.mvrestore.deck.AndroidUrlBridge { *; }
-keep class io.mvrestore.deck.MainActivity$DeckJsBridge { *; }
-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod
