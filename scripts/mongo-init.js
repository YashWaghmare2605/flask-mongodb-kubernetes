const database = db.getSiblingDB(process.env.MONGO_DATABASE);

database.createUser({
    user: process.env.MONGO_USERNAME,
    pwd: process.env.MONGO_PASSWORD,
    roles: [
        {
            role: "readWrite",
            db: process.env.MONGO_DATABASE
        }
    ]
});

print("Application database user created successfully.");